# 60 · Cohesion: one model of ideas, messages and memory

**Status:** PROPOSAL, Dec 17 2026. A review of the next-phase design set (52, 54, 55, 56, 56a, the storage spec 57, and the PRD and TRD being written as 58 and 59) against the owner's goal. Nothing here is the owner's ruling unless it is marked **(Ish)**. The owner's open choices are listed in §8.
**Why it exists.** The owner asked for the architecture to be light and fast but robust and durable. It should be built from ideas and connections, not monolithic text messages and statements that can't be read without their context. And the PRD, TRD, architecture, workflows and connections should all agree with each other and with the theory of the mind (55).
**How to use it.** This doc is the tie-breaker for the things it covers: the idea unit (§3.1), the message kinds (§3.3), the two lanes (§3.4), durability (§3.6) and forget (§3.7). Where 52, 57, 58 or 59 disagree with it on those, this doc wins until the owner rules otherwise, and the other doc gets fixed. Everything else stays in its home doc (§6).
**Stack-neutral.** The owner said on Dec 17 that servers, containers and frameworks such as Haystack or LangChain are acceptable where they save work ("don't reinvent the wheel"). A separate study is choosing a stack for each layer. This doc fixes the **contracts**: what an idea is, what a message is, what durable means, and what happens on failure. Those contracts hold whether the log is SQLite, NATS JetStream or something else. A stack is chosen by how well it meets them.

---

## 1. The goal, in one paragraph

LucyTop is a universal control plane for one person's computer **(Ish)**. Its mind is "a mind of linked ideas that you and your voices share. It notices what matters on the machine cheaply and all the time, thinks in words only when it is worth the usage, and gets better at both" **(Ish)**. So the unit of everything is an **idea with its connections**: what it is about, who said it, what caused it, where it came from, and how it links to other ideas. Messages carry ideas. Stores keep ideas. Recall walks connections. Text is how an idea is shown to a person or a model, not the thing the system stores and reasons over.

### 1.1 Glossary: the machine bus and the mental corpus (Ish, Dec 17)

"Bus" has meant two different things in these docs. Ish asked that every doc say which one it means, and named the mind's side **the mental corpus**, short for the corpus callosum. From here on a doc uses one of these terms. Bare "bus" appears only inside code names.

| Term | What it is | Made of | Words that go with it |
|---|---|---|---|
| **Machine bus** | The computer bus: how a message gets from one process to another and is kept. It deals in envelopes, bytes, lanes and sockets, not meaning | **The log** and **the live lane**, both delivered by one transport: the Unix socket and `lucyd`'s WebSocket, the outbox relay, and NATS only in the team profile | append, acknowledge, commit, segment, outbox, relay, fan-out, socket, lane, replay by id, backup, `synchronous=FULL` |
| **The log** | The durable lane of the machine bus. It keeps the mental corpus's lines and every act, and it is the mind's long-term memory (55: "available") | Durable messages only, in order, with ids from the log's key, in one file rolled by year or size, acknowledged once on disk, kept until forget (acts tombstoned) | append, kept until forget, folded, replayed |
| **The live lane** | The other lane of the machine bus: messages that cross processes and are not kept | `state.changed`, `attend`, `pad.show`, `system.*` | delivered, dropped, current state on reconnect |
| **Mental corpus** (the corpus callosum) | The mind's pub/sub (55, Ish's role map): the conversational layer where you, Mike, Luke, Lucy and the librarian talk and pass ideas. It deals in conversations, speakers and ideas, not sockets | Conversations; mind topics (`conv/`, `idea/`, `task/`, `voice/`, `world/`); each participant's subscriptions in three modes (hear, murmur, speak); Mike's scheduler choosing one speaker per conversation; replay as gist plus latest lines | hear, murmur, speak, subscribe, conversation, speaker, turn, inject, listen, react |

**How they relate.** The mental corpus runs on the machine bus. Every mental corpus message is an envelope on the machine bus, and the durable ones are kept in the log. The mental corpus carries the Speech and Mind families of §3.3, the world's `observe` (what the mind perceives) and the subscriptions (`sub`, `unsub`). The Control and Plumbing families, `exec.out`, `app.in` and the routine `state.changed` readings use the machine bus but are not part of the mental conversation. A voice is in the mental corpus. A socket, the outbox and a segment file belong to the machine bus. "Each voice listens, reacts and injects" describes the mental corpus. "Acknowledged means on disk" describes the machine bus.

**Where each kind of memory lives** (55's three levels and its places, mapped to the two):

| Memory | Where it is kept | How it relates to the mental corpus | How it relates to the machine bus | 55's level |
|---|---|---|---|---|
| **Log lines** | The log | Every line said or formed in the mental corpus, kept verbatim. Recall's lowest level returns these | It *is* the machine bus's durable lane | Lowest: available |
| **The graph** (ideas, links, open loops, live conversations and episodes) | `mind.sqlite3`, rebuilt by folding the log | What the mental corpus talks about. A change reaches it only as an `idea.*` message in the mental corpus, never by a direct write | Folded from the log by `lucyd` (pure fold, §3.8); rebuildable, so it needs no backup of its own | Middle: accessible |
| **Front of mind and working sets** | Activation in memory in `lucyd`, rebuilt from the graph and the log | What each participant is attending to now, globally and per voice. Wake packets are built from it | Shown on the live lane as `attend`. Never on the log | The graph's hottest part |
| **The Stacks** | Markdown pages in their own git folder, with related embeddings and sources | Important things saved for later: what you keep, what Mike makes for you, the gist rule. Pages reach voices as wake packet items and cite their log lines | A write is a git commit announced on the machine bus; the pages are not on the log, but their sources are | Top: kept |
| **World record and index** | `state.sqlite3` (exact machine state, history, actions, tasks) and `knowledge.sqlite3` (library, file map, vectors, FTS) | Outside the mind. Only a reading that surprises, or an act's outcome, enters the mental corpus, as `observe` with refs into these rows. Ideas point at them through `about` | Routine readings cross on the live lane as `state.changed`. Acts and their results are on the log as `exec.out` and `app.in`. The world record is backed up; the index is rebuildable | Beside the three levels |
| **Know-how** (tools, chains, habits, skills, prompts) | The catalog: `tools/` and the data folder, versioned in git, indexed in `knowledge.sqlite3` | A `know_how` idea points at it, so the mind can recall how to do something | A tool run is `tool.call` and `tool.result` on the log; approval by hash is an owner door message | Beside the three levels: procedural |

**The librarian moves memories between these places (Ish, Dec 17).** "The librarian is guided by Mike and what is in the mental corpus and moves around the memories to where they need to be to be used, and grabs them if needed by the voices." So the librarian is the mental corpus member that does memory logistics, by arithmetic in the silent chamber (55):

- **Guided by** Mike (what he puts front of mind, routes and schedules) and by what is being said and formed in the mental corpus (the live conversations, ideas and surprises it hears).
- **Moves** memories to where they will be used: from the log into the graph (rehydrate), up into front of mind and a voice's working set (attend, as activation on the live lane), down to dormant when unused, and into the Stacks when the gist rule or Mike says so (consolidate). Each move that changes the graph is an `idea.*` message on the log; activation moves are live only.
- **Fetches** a memory when a voice needs it: recall from the lowest level up, and the nearest items in each wake packet, every one with its origin.
- It never decides anything about the world or acts on it, and it never speaks for Mike.

**Code names stay.** `plane/bus.py`, the `Bus` interface, `bus.sock`, `--bus`, `bus.append`, `bus-index` and `bus.segment.*` all name the machine bus. Nothing in code is renamed for this.

## 2. What is wrong today

Each finding names where it is and what fixes it. Severity is the harm if it ships as written. Likelihood is the chance a coder builds it as written.

| # | Finding | Where | Severity | Likelihood | Fix |
|---|---|---|---|---|---|
| 1 | **Ideas will be paragraphs.** Nothing says how a voice turn becomes ideas, or that an idea must say what it is about. "Every voice turn leaves its ideas behind" plus a `kind` list that includes `reply`, `conversation` and `context` invites storing whole replies as ideas. Today's grammar of thought (`subject relation object {roles}`, `knowledge/grammar.py`) isn't mentioned anywhere in the new model. | 52 §10.7, 55 "An idea: anatomy", 56 M3, 57 §6 | High | High | §3.1, §3.2 |
| 2 | **Statements can be stored without context.** `cause`, `source` and `related` are nullable. `author` is a short name while the machine bus envelope's `src` is `component:function`, so the function is lost. Links carry no cause. This is exactly the "contextless statement". | 57 §5, §6; 52 §3.3 invariant 4 | High | High | §3.1, §3.5 |
| 3 | **Acting could be gated on confidence.** Today only a confirmed fact from the collector, an index of machine state or the owner may act (`may_act`). The new `ideas` schema has only `confidence`, so a coder will gate acts on a number that anyone can raise by repetition. | 57 §6; CLAUDE.md "Grammar of thought" | High | Medium | §3.1 |
| 4 | **Two message dialects.** 52 uses `from`/`to`/`refs[]` and kind `idea` with a revision. 57 uses `src`/`dst`, `idea.rev`, and a dozen kinds 52 never lists (`link`, `link.end`, `use`, `sub`, `unsub`, `schedule`, `dormant`, `rehydrate`, `journal.*`, `stacks.page`, `backup.done`). 55 names twelve movements under different names again. M2 would build schemas from 52 that reject 57's events, and the fix a coder reaches for is loosening the schema, so bodies become free text. | 52 §3.2, 57 §5–6, 55 "The movements" | High | High | §3.3 |
| 5 | **Are machine readings on the machine bus or not?** 52 §1.3, channel 9 and §10.3–10.4 put `state.changed` on the machine bus. 55 and 57 keep it off. The Tauri app is a separate process, so if readings never cross a process boundary, tiles never update. | 52, 55, 57 | High | High | §3.4 |
| 6 | **The machine bus's single writer is a single point of failure.** Publishers live in many processes (MCP servers, hooks, Lazy, the CLI, the task runner, the librarian). Queuing every publish to one writer in another process loses events when that process restarts, and it breaks today's guarantee that an act and its event commit together. | 57 §3, §5; 52 §11.13 | High | High | §3.6 |
| 7 | **"Durable" isn't.** `synchronous=NORMAL` can lose the last commits on power loss, and on macOS `fsync` doesn't flush the drive cache without `fullfsync`. The storage test says "nothing committed is lost". | 57 §3; 52 §11.4; 56 M1b | High | High | §3.6 |
| 8 | **The global id lives in a second file.** Ids handed out from `bus-index.sqlite3` and events written to a segment are two transactions. A crash between them gaps or reuses ids, and resume-by-id breaks. | 57 §4 | High | Medium | §3.6 |
| 9 | **Forget fights the record.** Deleting "cause descendants" deletes Lucy's acts and their audit trail, and it leaves dangling causes. Rewriting closed segments under open, memory-mapped readers can keep serving forgotten bytes. And "forget reaches backups" can't reach Time Machine or another disk, which the same doc recommends. | 57 §5, §13 | High | High | §3.7 |
| 10 | **Replay is over-promised.** "Byte-for-byte" replay and "the scheduler's choice is reproducible" depend on wall-clock decay, usage meters and embedder digests. A coder will either fake the test or stall on it. | 57 §5b, §6 | Medium | High | §3.8 |
| 11 | **(Settled: circuit breakers, §3.9.)** **"No hard caps" could be read as "delete the safety budgets".** The kickoff prompt says build no allowances. 52's invariant 8 says every channel has a size and rate cap. Today's code relies on `initiative.CAPS`, `chat.RELAY_BUDGET` and `ideas.per_hour`. With four headless voices and Lucy able to act, removing all of them invites voice-to-voice loops that burn the subscription and act unattended. | 56a, 56 M5, 57 §1 rule 7, 52 §3.3 | High | Medium | §8, question 1 |
| 12 | **Values disagree.** Front-of-mind capacity was about 4 in 55 and at most three in 54 (now settled: a dial, §3.9). Arithmetic ideas are "rate-capped" in 55 and "paced by a dial, not capped" in 52 and 56. | 54, 55, 52 §10.7 | Medium | High | §3.9 |
| 13 | **The wake packet is one block of text.** It's assembled in bytes, section by section, so a voice re-reads paragraphs every turn. It can't point at an idea, ask for more of one, or see why an item is there. | CLAUDE.md "The wake packet"; 52 §2.1 | Medium | High | §3.2 |
| 14 | **Weight against "light".** Subscriptions with modes and filters, a scoring scheduler, a context-mean vector per idea, personalised PageRank, monthly segments joined by `ATTACH` (SQLite allows 10 by default), and a target of 2,000 events a second against an estimate of 10,000 a day. Each may be right, but none is measured yet. Ish ruled (Dec 17, 57 §17 Q5) that murmur, the scored scheduler, PPR and per-idea context vectors are built now and on, each with its dials and gauges. | 57 §5, §5b, §10, §11; 52 §11.9 | Medium | High | §3.10 |
| 15 | **The SQLite floor.** JSONB needs SQLite 3.45 and STRICT needs 3.37, while many Linux Pythons link an older system SQLite. "Any laptop" breaks at install. | 57 §3, §5 | Medium | High | §3.6 |
| 16 | **Too many homes for the same thing.** Storage is in 52 §11 and 57. The interface back end is in 52 §10 and 54 §12. A PRD (`Universal_Meta_Controller_PRD.md`, Dec 10) predates the mind and Mike, and the new PRD and TRD are being written beside it. Numbering already collided once. | docs/design | Medium | High | §6 |
| 17 | **The frame.** The owner's concrete complaints were that memory shares an eviction budget with machine state and that nothing is backed up. Both are fixed by one milestone. The design that arrived is a full event-sourced pub/sub with a scheduler. The owner asked for the conversational pub/sub **(Ish)**, so it stays, but it must earn each piece by measurement (§3.10). | 52 §11, 57 | Medium | — | §3.10, §7 |

## 3. The cohesive model

### 3.1 The unit: an anchored idea

An idea is **one claim, readable on its own, tied to what it is about, who said it, why, and where it came from**. Fields beyond 55's table are in bold.

| Field | Rule |
|---|---|
| `id` | Stable, sortable (ULID) |
| `text` | **One claim**, in words a person reads without opening anything else: it names the thing (a disk by its name, not `node:4412`), says when if time matters, and has no bare ids, pids or paths without a word of what they are. A long thought is several ideas linked `part_of` a composite |
| **`form`** | Optional compact statement in the existing grammar of thought: `subject relation object {roles}` (`knowledge/grammar.py`). Arithmetic and tools write it, and voices may. It's what rules, chains and `facts()` read |
| `kind` | One of: `claim` (information, an observation, a hypothesis), `question`, `intent` (a loop or plan, with `commitment`), `preference` (the owner's standing rules), `composite` (a group of ideas), `episode` and `conversation` (composites whose parts are mental corpus lines kept in the log), `know_how` (points at a tool, skill or prompt). Today's long list (snippet, reply, context, relation, prompt…) folds into these: a **reply is not an idea**, it's a message that carries ideas; a **relation is a link**, not a node; **context** is a `claim` or `preference` the owner gave |
| `author` | The full `component:function` that formed it (`owner`, `session:lucy`, `librarian:surprise`), never inferred. When arithmetic acts for a voice, the author is the arithmetic, with **`for: lucy`** |
| **`about`** | At least one ref (into the world record: a disk, file, app, person, Stacks page) or one typed link to another idea. **An idea with neither is refused.** This is the anchor that kills the contextless statement |
| `cause` | The log id of the message that formed it. **Never empty** (§3.5) |
| `source` | Where and how it was found: a list of `{kind, locator, where, how, at, fp}`. **Never empty.** An idea a voice thought up names its turn and what it read; an owner idea names the owner's line |
| `links` | Typed edges: `part_of`, `supports`, `contradicts`, `predicts`, `refines`, `about`, `similar`, `answers`. Each link carries its own `author`, `cause`, `confidence` and validity |
| `confidence`, `accessibility`, `valid_from`/`valid_to`, `lineage`, `commitment`, `local_only` | As in 55 |
| **`may_act`** | Derived, never stored by hand: true only for a confirmed claim whose source is the collector, an index of machine state, or the owner. Kept from today's grammar of thought. **Confidence never grants acting** |
| `related` | As 55: the context it was formed in. Store the **ids** of what was in context now (cheap). Also keep a per-idea context vector from the start, so recall can use it to trigger related memories (Ish, Dec 17: built now, on; §3.10) |

**Signals are not ideas.** Arithmetic notices a lot: a counter moves, a reading departs from its norm a little, two things co-occur. Those are **signals**. They raise activation and show on the deck, but they don't become ideas until they can pass the bar above: one readable claim, anchored, sourced. The narratives (`config/data/narratives.yaml`) are how arithmetic words a signal into an idea. If no narrative fits, it stays a signal. This is what keeps the graph free of "💡 node 4412 co-occurs with job storage".

### 3.2 Messages carry ideas, not paragraphs

A message has three parts: **the envelope** (§3.3), **the words** (for people and models, optional), and **the ideas** (deltas to the graph). Words are rendered from ideas, or carried beside them. The graph is built from the ideas, never by parsing the words later.

**A voice's turn ends with structured output** (the headless engine streams JSON, 52 §2.1). Beside its reply text, a voice returns a small block of deltas:

```yaml
ideas:
  - new: {text: "Photos re-sync causes the disk latency", kind: claim,
          about: [ref: disk/Macintosh HD, link: {refines: 01JF8…}], confidence: 0.6}
  - revise: {id: 01JF8…, text: "…"}
  - link: {from: 01JF9…, type: contradicts, to: 01JE2…}
  - commit: {id: 01JF8…, commitment: tracked, cue: {stream: dropbox.sync}}
```

The session host validates it against §3.1 (refusing an idea with no anchor, and telling the voice why in the next turn), fills `author`, `cause` and `source` from the turn itself, and publishes one `idea.*` event per delta. Today's reply marks (`rule: yes`, `corrected: …`, `plan:`, `agree:`) become entries in the same block. If a voice returns no block, its turn still forms nothing silently: the librarian may offer at most a candidate idea per turn from the reply, marked as its own (`author: librarian:extract`, `for: lucy`) at low confidence.

**The wake packet is a ranked subgraph, not a page.** Each line is one idea with its handle and the reason it's here:

```
#01JF8 claim  "Photos re-sync causes the disk latency"   Lucy · 3d · fairly sure · in mind (you focused it)
  ← refines #01JE2 "disk latency spiked during Dropbox sync"   librarian · 2w · unsure · dormant, brought back by cue
#01JFA intent "watch the next sync"   tracked by Lucy · cue: dropbox.sync fired 2 min ago   ← woke you
```

The voice can expand any handle (`recall(id)`), reply about it by id, and link to it. It never has to re-read what it already knows. The packet stays inside `mind.context_bytes`, and the order is: what woke you, the owner's standing preferences, front of mind, the cause chain of the waking message, the nearest ideas by the walk, open loops it holds, and what waits on the owner. Each is a set of idea lines, not a prose section.

**The owner's words still travel verbatim** (52 §3.3 invariant 1). An owner line is a `say` message with its exact text. Ideas formed from it are separate, linked by `cause`.

### 3.3 One kind registry

All message kinds sit in five families. Each kind is either **durable** (on the mind's log, replayed, kept until forget) or **live** (delivered, never stored on the log; its record, if any, is elsewhere). M2 builds one JSON Schema per kind from this table, and both 52 and 57 cite it rather than keep their own lists.

| Family | Kind | Lane | Who may emit | Notes |
|---|---|---|---|---|
| **Speech** | `say` | durable | owner doors only | The owner's exact words; `intent` is the input kind (52 §5.2) |
| | `deliver` | durable | session host | The owner's words verbatim, plus Mike's routing note |
| | `ask` | durable | any voice, Mike | Needs exactly one `response` |
| | `response` | durable | the asked party (Mike for the owner) | One per ask, revised in place (`rev`, `prev`) |
| | `utterance` | durable | a voice | A voice's words in a conversation; carries its `ideas` block's ids in `refs` |
| | `handoff`, `propose`, `agree` | durable | Luke, Lucy | As today; each also an `ask` with one `response` |
| **Mind** (55's movements) | `idea.form` | durable | anyone (§3.1 bar) | Movement 2 |
| | `idea.revise` | durable | anyone | Movement 5; also composites marked stale |
| | `idea.link`, `idea.unlink` | durable | anyone | Movement 5; `unlink` sets `valid_to` |
| | `idea.commit` | durable | anyone; only the loop's owner closes | Movement 6 |
| | `idea.dormant`, `idea.rehydrate` | durable | librarian | Movements 8, 9 |
| | `idea.compose` | durable | librarian, voices | Movement 10 |
| | `idea.supersede` | durable | anyone with evidence, the owner | Movement 11 |
| | `idea.pin` | durable | owner doors only | |
| | `attend` | live | librarian | Movements 3 and 7 are activation, rebuilt from the log; they're shown, not stored |
| | `wake` | durable | librarian (gated) | Movement 4, ignition; carries why |
| | `schedule` | durable | Mike's scheduler | Who got the turn and why (only when there was a choice) |
| **World** | `observe` | durable | librarian:surprise | Movement 1: a reading that departed from its prediction, or an act's outcome. Carries refs to the world-record rows, not copies |
| | `state.changed.<job>` | **live** | collector | Routine readings. Their record is the world record (`state.sqlite3`); they cross processes on the live lane so tiles update |
| | `exec.out` | durable | tools host | Every act leaving LucyTop, with its grant and undo ref |
| | `app.in` | durable | tools host | Every result coming back, fingerprinted |
| **Control** | `decide`, `forget`, `pause`, `initiative`, `laws`, `grant` | durable | owner doors only | Invariant 2 |
| | `action.proposed`, `action.decided` | durable | as today | One action lifecycle |
| **Plumbing** | `recall.query`, `recall.decided` | durable | asker, librarian | The answer's hits come back in the asker's `response` |
| | `tool.call`, `tool.result` | durable | voices, tools host | Bodies bounded; large output as an artifact ref |
| | `pad.show`, `pad.edit`, `pad.input` | live (`pad.input` durable) | anyone / owner | The owner's input is speech |
| | `sub`, `unsub` | durable | owner, Mike, self | Subscriptions are rebuilt from these |
| | `system.topology`, `system.map`, `journal.*`, `backup.*`, `bus.segment.*` | live | daemon | Operational; their record is the journal or the audit |

Retired names: `thought` (a voice's inner line is an `utterance` to its own stream, or an `idea.form`), `idea` and `idea.rev` (now `idea.form`, `idea.revise`), `link`/`link.end`, `loop.changed` (now `idea.commit`), `use` (recall use is a field on `recall.decided`), `reply`, `result`, `recall.hits` (all folded into `response`), `memory.state` (a live view, not a message).

### 3.4 Two lanes, one envelope (the machine bus)

There is one envelope and one delivery socket. Every message has a `lane`: **durable** or **live**.

- **Durable** messages are appended to the mind's log, then delivered. They're replayed, kept until the owner's forget, and folded into the graph.
- **Live** messages are delivered to whoever is subscribed, across processes (the Tauri app included), and dropped. A client that reconnects asks for the current state, not a replay. Their record, where one exists, is the world record or the journal.

This settles finding 5. Machine readings are live (tiles update, the librarian's perception hears them) and stay off the log. Only what perception judges worth remembering becomes an `observe` on the durable lane.

### 3.5 Provenance is not optional

- **Every durable message has a `cause`**, except the two roots: `say` (the owner) and `observe` (the world). A loop's time cue firing points at the `idea.commit` that set the cue; a habit's run points at the `observe` it answered, with the owner's `decide` that approved the habit in its `refs`. So following causes back always ends at the owner or the world. This is 52 §3.3 invariant 4, now enforced by the schema (NOT NULL except for root kinds).
- **Every idea and every link carries `author`, `cause` and `source`.** The session host and the librarian fill them from the message that formed them, so a voice can't forget to.
- **`author` is the full `component:function`**, the same string as the envelope's `from`.

### 3.6 Durable means acknowledged and on disk

These are contracts any log implementation must meet. Where it's SQLite, here is how.

1. **Acknowledged means durable.** A publish returns only after the message is on disk. For SQLite: the log file runs `synchronous=FULL`, and on macOS `fullfsync=ON` and `checkpoint_fullfsync=ON`. Durable traffic is about one message a second at most (10,000 a day is the estimate), so the cost is nothing. Rebuildable stores (graph, index, caches) keep `NORMAL`.
2. **Any process may append.** No single writer process. For SQLite: append under the database's own write lock (`BEGIN IMMEDIATE`, busy timeout), as `store.publish` works today. Whoever holds `bus.sock` tails the log by id and fans out. If the socket's owner is down, publishing still works, and subscribers fall back to reading the log, as they do today. Batching writer threads are for high-rate files only (the world record), never for the mind's log.
3. **An act and its event commit together.** The transactional outbox: a caller that changes the world record writes its event into an `outbox` table in the same file and transaction. A relay moves outbox rows onto the log in order and marks them sent. Today's `events` table in `state.sqlite3` already is that outbox. Keep it, shorten its retention to "until relayed plus a day", and the log becomes its durable home. This works the same whether the log is a SQLite file or a server.
4. **Ids come from the log itself.** The log's own primary key is the id. When a segment rolls, the new one is seeded from the last id of the old one, and the index records it after the fact. No second file hands out ids.
5. **One file until it's measured too big.** One log file, rolled by year or by size, never by month. Search runs per segment in a loop, never by `ATTACH`ing all of them.
6. **The SQLite floor is checked at install.** `sqlite3.sqlite_version` is read. Below 3.45, bodies are JSON text instead of JSONB. Below 3.37, tables aren't `STRICT`. Nothing else changes.
7. **Backups first.** Nightly `VACUUM INTO` of every file, closed segments copied once, git bundles of the Stacks and the catalog, and a weekly restore drill (57 §13). This is the owner's actual complaint, so it ships before any data moves.

The test is **"nothing acknowledged is lost"**: kill the process and cut power mid-stream, and every message a publisher was told succeeded is there after restart.

### 3.7 Forget, consistent with the record

The owner's forget leaves nothing of the words **(Ish, ruling (a))**, and the record must still hold together.

- **Content is erased; the skeleton of acts stays.** A forgotten idea, its revisions, its links, its vectors and the ideas derived only from it are deleted. A message that is an act (`exec.out`, `action.*`, `decide`, `tool.call`) is not deleted. Its body becomes a content-free tombstone ("forgotten #id by owner at time") and its id, kind, author, time and `cause` stay, so the audit and the cause chains still hold. This is today's `erase.KEEP` rule, carried forward.
- **Rewrites are swaps that readers notice.** A segment rewritten by forget gets a new generation number. Readers re-open when the generation changes, so no memory-mapped reader keeps serving the old bytes.
- **Backups on this machine are rewritten. Copies elsewhere are out of reach, and the owner is told so.** Forget can't rewrite Time Machine or another disk. The owner's choice (§8 question 3) is between accepting that plainly, or encrypting each backup segment with its own key kept on this machine, so forget destroys the key and every copy anywhere becomes unreadable.

### 3.8 Replay you can test

- **The fold is a pure function of the log.** Applying the same messages in the same order gives the same graph.
- **Decisions are recorded, not re-made.** Anything that needed the clock, a vector, a model or the usage meter to decide (a merge, a dormancy, a rehydrate, a schedule choice, an arithmetic idea) is emitted as a message carrying its inputs and result. Replay applies the result and never re-decides.
- **The test compares a canonical dump** (sorted rows, rounded floats), not file bytes.
- **Activation isn't replayed.** It's live state, snapshotted and decayed from its snapshot time.

### 3.9 Values settled (proposals until the owner says otherwise)

- **Front-of-mind capacity is a dial with gauges, not a number** **(Ish, Dec 17, under the no-hard-caps rule)**. A composite counts as one item. Older texts that say "about 4" or "at most three" read as the dial's starting point.
- **Pacing.** Arithmetic idea formation, consolidation and recall breadth are **dials** (lessen, hold, strengthen) with gauges, as the owner ruled. 55's "rate-capped" becomes "paced by a dial". **Circuit breakers, not caps (Ish, Dec 17).** No allowance per voice (no actions per hour, no tokens per day). A breaker watches for a loop: voice turns, relays or acts that add no new idea, link or outcome. When one trips, it pauses that loop, not the whole system, and tells the owner what tripped and why, with a resume. Its sensitivity is a dial with gauges. Message size bounds stay. Today's `initiative.CAPS`, `chat.RELAY_BUDGET` and `ideas.per_hour` stay in place until the breakers that replace them are built and tested; then they become the breakers' starting dials.
- **Bounds that are not behaviour.** Bytes per message, hops per walk and items per packet are fixed sanity bounds. A message over its bound is refused, never cut (invariant 8, reworded: "every channel has a size bound").

### 3.10 Light, and what gets built now

The owner wants the conversational pub/sub first-class **(Ish)**. **Ish ruled on Dec 17 (57 §17 Q5): "Build all of it now, on."** Murmur, Mike's scored turn scheduler, the personalised PageRank walk and the per-idea context vectors are built in their milestones and run from the start. None of them waits for the M0 evaluations. Each one comes with its dials and gauges (no caps, §3.9), and the evaluations then tune the dials instead of deciding whether a piece exists.

| Piece | Built now, on | Dial (lessen or strengthen) and gauges |
|---|---|---|
| Topics (`conv/`, `idea/`, `task/`, `voice/`, `kind/`) | Indexed queries on the log's typed columns | — |
| Subscriptions | Defaults in `config/` plus `sub`/`unsub` messages. All three modes from the start: hear, **murmur** (arithmetic acting for a voice: tag, propose a link, set a cue; authored `librarian:* for: <voice>`; never a model call) and speak | Murmur relevance dial per voice; gauges: murmurs per voice, how many the voice later kept or undid |
| Who speaks next | **Mike's scored scheduler**, one speaker per conversation at a time. Every choice is recorded as a `schedule` message with its inputs, so replay reproduces it (§3.8). The code rules (the owner's asks first, then whoever was addressed, then the loop's owner) stay as hard ordering above the score and as the fallback when the scheduler is down | Weight dials for the score's terms; gauges: re-routes by Ish, turns that added nothing (they feed the circuit breakers, §3.9) |
| The walk | **Personalised PageRank** over typed links, seeded from the fused hits, front of mind and the working set, damped by hops and fan-out | Damping and reach dials; gauges: recall@5 against one-hop spread on the M0 harness, walk time against the 30 ms budget |
| `related` | Context ids **and** a context vector per idea, written at formation in `item_vecs` | Weight of `related` in recall; gauge: recall with and without it |
| Throughput target | 50 durable messages a second, p99 commit under the batch window plus 10 ms | Higher when traffic says so |
| Vector index | Exact search over vectors stored as rows | An ANN index (`ann` extra), past measured size |

The sanity bounds of §3.9 still hold (bytes per message, hops per walk, items per packet), and the M0 harness still reports on each piece at every milestone, so a piece that hurts shows up as a number Ish can act on.

### 3.11 With the recommended stack (study of Dec 17)

The stack study (one daemon, borrowed engines, no containers by default) fits these contracts. These are the points where the two must be read together:

- **The daemon (`lucyd`) owns the schemas, the fan-out, the scheduler and the protocol. It doesn't own every append.** A hook, the CLI, an MCP server or Lazy must still be able to record a durable message when `lucyd` is down or restarting. So they write to the log (or their file's outbox) under SQLite's lock, as §3.6 items 2 and 3 say, and `lucyd` relays and fans out when it's back. "Every store writer in the daemon" applies to the rebuildable stores (graph, index, vectors), not to the log.
- **The `Bus` interface** (SQLite by default, NATS JetStream for the team profile) must meet §3.3 to §3.8 on both backends. JetStream acknowledges a publish only after storage, so "acknowledged means durable" holds there too. Ids are each backend's own sequence.
- **The log isn't split by month.** The study quotes an older draft of 57. The rule is one file, rolled by year or by size, searched one segment at a time (§3.6 item 5, and 57 as revised).
- **sqlite-vec** replaces the vector snapshot, with vectors as rows in the same transaction as their text. Its pre-1.0 status and the Python builds that can't load extensions are why the numpy fallback stays, and why the install check covers it (§3.6 item 6).
- **Managed model servers** (Ollama first, with leases and idle stop) are world-lane acts. Starting, loading and stopping go out as `exec.out`, readiness comes back as `app.in`, and pulls and installs are owner decisions.

## 4. Workflows, end to end

Each flow is a chain of messages, joined by `cause`. **Bold** marks where ideas are formed or moved.

```mermaid
flowchart LR
  subgraph Roots
    O[Owner: say]:::root
    W[World: collector reading]:::root
    T[Time / habit]:::root
  end
  W -- live: state.changed --> P[Perception<br/>librarian]
  W -- live --> D[Deck tiles]
  P -- durable: observe --> L[(Mind log)]
  O -- durable: say --> L
  T -- durable --> L
  L --> F[Fold] --> G[(Idea graph)]
  G --> A[Attention: activation, front of mind]
  A -- durable: wake --> S[Session host: voices]
  L -- deliver --> S
  S -- utterance + idea.* --> L
  S -- tool.call --> X[Tools host]
  X -- durable: exec.out --> M[Machine and apps]
  M -- durable: app.in --> L
  S -- response --> R[Reply]
  classDef root fill:#2a2420,stroke:#e7c26b,color:#e7c26b
```

**A. The owner asks.** `say` (exact words, intent) → Mike's code routing picks a voice (`schedule` only if there was a choice) → `deliver` (verbatim plus a routing note) → the voice's turn starts with a packet of idea lines (§3.2) → the voice reads by `recall.query` (memory before looking) → `utterance` + its **`idea.form` / `idea.link`** → one `response` to the owner, revised in place → shown in the Reply.

**B. The machine surprises.** `state.changed.storage` (live) → perception scores it against its prediction → a departure becomes `observe` (durable, refs to the rows) → **if no idea covers it and a narrative fits, `idea.form`** (author `librarian:surprise`, about the disk, low confidence) → activation rises; if it reaches front of mind, fits a voice's lens and Initiative and usage allow, `wake` → as A from the voice's turn.

**C. A voice acts.** `tool.call` inside a grant → the tools host checks grade and grant → `exec.out` (with the undo ref) → `app.in` (fingerprinted, filed) → outcomes pair before and after → **`idea.revise` or `idea.supersede`** of what the act was about, and a `predicts` link learned if it went well.

**D. Recall before looking.** `recall.query` → the ladder, cheapest first: exact → full text → vectors → walk → the source pointer → look at the machine → a model → `recall.decided` (rung, why, cost) → hits, each an idea line with its origin and its raw log lines → **a dormant hit is `idea.rehydrate`d**, flagged if something newer contradicts it.

**E. An idea's life while idle.** Consolidation reads the graph → **`idea.compose`** (a composite of a cluster, `part_of` links) → a voice words it in an idle batch (`idea.revise`) → unused ideas `idea.dormant` → a cue later `idea.rehydrate`s them.

**F. The owner forgets.** `forget` (owner door, after the ⚠ card listing everything it takes) → lineage finds the derived ideas → ideas, links and vectors deleted; acts tombstoned in place (§3.7) → segments rewritten with a new generation → local backups rewritten → one tombstone message saying who forgot what and when.

## 5. Failure modes: what degrades, what never breaks

| Down | What degrades | What never breaks |
|---|---|---|
| Collector | Tiles go stale (marked), no new readings, perception idle | The owner's terminal, Lazy's own commands, F12, owner doors, the log |
| Librarian | No new arithmetic ideas, no fold (the log keeps everything; the fold catches up from `folded_to`), recall falls back to keywords in the caller | Voices, deliveries, acts, the log |
| Session host | Voices can't be woken; owner lines are logged and delivered when it returns; the surfaces say so | The terminal, the deck, owner doors, the log |
| `bus.sock` owner | Live delivery stops; subscribers read the log by id | Publishing (any process appends) |
| Mike (model) | Code routing only, which is the default anyway (52 §5.1 rule 3) | Everything else |
| Claude (usage limit or offline) | Voices wait quietly ("AI offline"); arithmetic keeps running | The whole silent chamber, the terminal, the deck |
| Power loss | The last uncommitted world-record batch | Every acknowledged durable message (§3.6) |
| Disk loss | Everything since the last backup | Last night's backup, and closed segments copied once |

## 6. One home for each topic

| Topic | Home | Others link to it |
|---|---|---|
| The goal, users, requirements and acceptance | **58 PRD** | Supersedes `Universal_Meta_Controller_PRD.md` (Dec 10), which stays as history |
| Components, interfaces, technology choices, test strategy | **59 TRD** | |
| System shape, channels, roles, computer control, the interface back end | **52** | §11 shrinks to a summary of 57 |
| The idea unit, message kinds, lanes, durability, forget, failure modes | **60** (this doc) | 52 §3 and 57 cite it |
| Storage schemas, jobs, recall query plans, backup, migration | **57** | |
| The theory: why ideas, memory levels, movements, clocks, self | **55** | |
| The interface: the Tauri app, the Pad, the deck, modes | **54** | 54 §12 is the front end of 52 §10 |
| Milestones and test points | **56**, with **56a** the kickoff prompt | |
| The owner's rulings | **23** | |

## 7. How we'll know

**Done right, checked at each milestone's test point.**
- Every recorded message validates against the registry (§3.3), and no schema allows a free-text body for a mind kind.
- No idea in the graph lacks `about`, `cause` or `source`, and none is longer than one claim (a structure test counts sentences).
- Kill and power-cut tests lose nothing acknowledged.
- A replay of the log gives the same canonical dump.
- Forget leaves no words in the log, the graph, the index or local backups, and every cause chain still resolves.
- The base install passes on macOS and on a Linux whose SQLite is older than 3.45.

**The right thing, checked by the owner at the end of M3, M4 and M5.**
- **The graph reads like thoughts.** Ish opens the mind graph after a working day and reads ten ideas at random. Each makes sense without opening anything else. Target: nine out of ten.
- **The packet is smaller and better.** Wake packets carry fewer bytes than Beta 2's for the same day, and recall@5 on the M0 evals is no worse.
- **Voices stop re-explaining.** On the replayed days, the share of turns that re-read something already known goes down.
- **It still runs on an ordinary laptop.** An 8 GB machine with no extras runs the silent chamber, the log and recall within the targets.

**Raise immediately** (to the owner, not at the next status):
- a voice reaches an owner door, or anything emits `decide`, `forget`, `pause`, `initiative` or `laws` from a non-owner door;
- an acknowledged message is lost;
- `local_only` text reaches a cloud engine;
- a circuit breaker trips (§3.9);
- a migration would drop old tables, or rewrite git history.

## 8. Decisions for the owner

1. **What stops a runaway loop**: settled (Ish, Dec 17): circuit breakers, not caps (§3.9).
2. **Law 6 wording**: settled (Ish, Dec 17: "law 6 wording is fine"): adopted in 48 and `config/prompts/laws.md` (52 §8).
3. **Forget and copies off this machine.** Accept that forget can't reach Time Machine or another disk, or encrypt each backup segment with a key kept here so forget can destroy it. Recommended: accept it plainly for Beta 3 and decide encryption with the backup milestone.
4. **Front-of-mind capacity**: settled (Ish): a dial with gauges (§3.9).
5. **The stack per layer**: settled by the stack study and Ish's rulings (§3.11; 59 §7). It meets §3.3 to §3.8 as written.
6. **Murmur, the scored scheduler, PPR and context vectors**: settled (Ish, Dec 17, 57 §17 Q5): built now and on, with dials and gauges (§3.10).
