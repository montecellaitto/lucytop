# 26 · Design: the knowledge library and the state of mind (Stage 4)

*Dec 13 2026, design partner. Status: **approved by the owner Dec 13 2026** ("yes", with its §7 calls); **build the baseline (§8) first**. Decisions quoted from `23_Direction_Decisions.md` (sections "Knowledge library placed after plan 20", "Embedder", "Knowledge library scope", "Vector store and state of mind"). Research: `26a_Research_Vector_Store_and_State_of_Mind.md`. Supersedes 08 §5.5 where they differ (08 §5.5 stays the source for memory columns, maturity and tiers 0–2).*

> **Superseded in part by 51 / 23 (Dec 14).** Doc 51 is the adopted design of the mind (it keeps this library, recall and the librarian). What changed: two numbers, accessibility and confidence, replace strength and maturity (remembered is not true); the owner's `forget` **erases** the item and every derived item that cites it, with content-free tombstones (was: archives, never deletes); "in front, never queried" and the assembled per-turn context are replaced by the wake packet (the Laws, what woke the voice, "since your last turn", what waits on the owner, the pause state, the nearest few items), and the voices grab or query the rest; anticipation becomes forecasts; Hebbian co-occurrence windows give way to associations learned from prediction; contradiction by recency becomes validity in time; self-modification has no count limits (`cooldown_days`, `max_per_week` 0) and is paced by evidence; Luke is "Luke · plans" and leads Lucy's work.

**Base:** after plan 20 is merged. Uses plan 19 (bus, journal, episodes, gateway) and plan 20 (task runner as a collector child, tool catalog, context recipes, actions/Decisions, F12 pause). Layout `src/lucytop/` (new subpackage `knowledge/`).

## 1. Intent

LucyTop should start out knowing the computer the way a very experienced developer knows their own machine, and then learn from everything it sees. Lucy, Luke, Lazy and the background tasks get the relevant knowledge **by meaning**, quickly, without knowing in advance where to look ("rapid recovery of relevant info that might be semantically similar but not directly obvious ... the key to the flexibility we want"). On top of that sits the **state of mind**: a living network of entities, concepts and ideas that Lucy and Luke grow in the background and share. The owner calls it "the consciousness of the control plane". It is a research track of its own; this design gives it a basic structure that meets the criteria and can be studied and improved later without rework.

## 2. Goals, non-goals, anti-goals

**Goals**
1. **Machine baseline at first start**, kept current: file-system map, settings, folders, applications, every application's manual.
2. **Experience on top:** what Lucy, Luke, Lazy and the collector saw and did; memories (automatic when novel, explicit on request or after asking).
3. **Decay toward "normal" and "recent":** experience fades into what the machine normally looks like and gives way to what just happened.
4. **One `recall()`** returning the best mix of meaning, keywords and structure in ~10–20 ms (p95 ≤ 40 ms) warm.
5. **State of mind** fed continuously without model calls; budgeted reflection for concepts and ideas; shared between Lucy and Luke.
6. Visible and controllable in Lucy Control (interim rows now; Knowledge section and the Mind window later).

**Non-goals (now)**
- Indexing the contents of the owner's own material in general (repos, notes, documents): only **summaries and text of frequently used files** (owner, Dec 13).
- A vector database server; an approximate index (both stay possible behind `recall()`).
- The Mind window and the tuning of the state of mind (own design, later).
- Learning loops that change behaviour (Stage 5); promotion to shortcuts stays a ★ Decision.

**Anti-goals (a failure even if it works)**
- LucyTop slowing the machine or freezing a pane while indexing.
- Secrets in the index, in a summary, in a prompt or in the graph.
- Running unknown programs to learn about them (no `<binary> --help` on arbitrary binaries).
- A memory, idea or concept changing anything by itself.
- Two agents convincing each other (echo).
- A metered provider used without the profile allowing it.

## 3. Approaches (owner picked B + C, no server)

| | Approach | Outcome |
|---|---|---|
| A | Everything in `state.sqlite3` | rejected: the baseline would compete with history in the store budget, a re-index would churn the collector's database, and a bad index couldn't be dropped safely |
| **B** | **Baseline separate from experience** | **chosen** |
| **C** | **A real vector engine and RAG over everything** | **chosen**, as exact numpy search + FTS5 behind `recall()`; a server (Qdrant) or ANN (usearch) can replace the engine later. Measured: 2.2 ms at 200k vectors on this Mac (26a §1) |

## 4. Design

### 4.1 Three files

| File | Holds | Lifetime | Writer |
|---|---|---|---|
| `knowledge.sqlite3` (new) | machine baseline documents and chunks; **all vectors** (baseline and experience); the FTS5 index; the file map | **rebuildable**: delete and re-index, nothing lost | the librarian |
| `state.sqlite3` (exists) | experience: `memories`, journal, episodes, history, changes, `documents` (state summary) | precious; retention and decay | collector, journal, librarian (memories only) |
| `mind.sqlite3` (new) | the state of mind: nodes, edges, per-agent activation | capped (`mind.max_mb`), pruned | the mind loop |

All WAL, 0600, in the data folder, each with its own budget and an eviction pass like the store's (`knowledge.max_mb`, `mind.max_mb`). Experience vectors are a cache too: they can be re-embedded from `state.sqlite3`. The existing empty tables `chunks`, `vectors`, `knowledge_fts` in `state.sqlite3` are dropped from SCHEMA in this stage (they move to `knowledge.sqlite3`); `memories` and `documents` stay.

### 4.2 Processes

- **Librarian:** its own process, collector scope `librarian`, supervised by the collector beside `tasks` (§6a.4; corrected Dec 13). It owns the ONNX embedding session (loaded on demand, ~150 MB; unloaded after `knowledge.idle_unload_s`), runs the indexers, the memory proposer and the decay pass, and is the only writer of `knowledge.sqlite3`. The collector never embeds and never calls a model.
- **Recall service:** the librarian answers recall over a Unix socket `<data_dir>/recall.sock` (0600; same pattern as plan 19's bus). Readers (Lucy's and Luke's MCP servers, Lazy, Control) send `{query, kinds, k, rerank}` and get results within `knowledge.recall_wait` (default 0.3 s). **When the service is not reachable, `recall()` falls back in-process to FTS5-only and says so** ("keyword search only — the librarian isn't running"). Readers never load an embedding model.
- **Mind loop:** a thread in the same process; ticks on bus events and every `mind.tick_seconds` (default 15).
- **F12 pause:** indexing, summaries and reflection pause (source `task`). Ingestion into the mind and recall keep working (no model calls, cheap).
- All work runs at low priority (nice 10, `knowledge.threads` intra-op threads, default 2).

### 4.3 The machine baseline (indexers)

Each indexer is a plugin with `discover() -> Iterable[Source]` and `read(source) -> Document | None`, per OS. macOS now; Linux sources listed for design 27.

| Indexer | macOS sources | Linux sources (27) | Embedded? |
|---|---|---|---|
| `manuals` | `man -w` paths (system, Xcode CLT, Homebrew), rendered with `mandoc -T utf8` or `man` with `MANPAGER=cat`; app Help Books (`*.app/Contents/Resources/*.help`); `/usr/share/doc`, `$(brew --prefix)/share/doc`; Homebrew `brew info --json=v2 --installed` | `man`, `/usr/share/doc`, `dpkg -L`/`rpm -qd` docs | yes, chunked by section |
| `apps` | `/Applications`, `~/Applications`, `*.app/Contents/Info.plist` (name, id, version, document types, URL schemes) | `.desktop` files | one doc per app |
| `settings` | `~/Library/Preferences/*.plist` and listed system domains (read the files, never `defaults write`), shell and tool configs (`~/.zshrc`, `~/.gitconfig`, `~/.config/**` text files) | `/etc` (readable), `~/.config`, dconf dump | yes, **masked** |
| `filemap` | `os.scandir` walk of `knowledge.roots` (default: HOME, `/Applications`, `/opt/homebrew`, `/usr/local`) with exclusions; metadata only | same | **no**: SQL + FTS5 path tokens; only directory/project summaries are embedded |
| `usage` | Spotlight `kMDItemUseCount`/`kMDItemLastUsedDate` (`mdfind`/`mdls`), LucyTop's journal (files Lucy/Luke/Lazy read), shell history (`~/.zsh_history`, path tokens only), recent git changes in repos found by the file map | desktop `recently-used.xbel`, journal, shell history, git | feeds the score |
| `files` | files with usage score ≥ `knowledge.summary_threshold` | same | summary + text chunks |
| `norms` | built from `state.sqlite3` history rollups, no model: per job, what is normal (usual processes, ports, services, containers, disk levels) | same | yes, one doc per job |
| `lucytop` | runbook, prompts, `config/` docs, design docs | same | yes |

- **Never read** (a list in code, `knowledge/guard.py`, like `SENSITIVE`): keychains, `~/.ssh`, `~/.gnupg`, `.env*`, `*.pem`/`*.key`/`*.p12`, password-manager stores, browser profiles, Mail/Messages, cookies, `~/Library/Containers` and `Group Containers` (other apps' private data), the LucyTop data folder itself, and anything over `knowledge.max_file_kb`. Everything read is masked (`store.mask_text`) before chunking, embedding, summarising or storing.
- **Never executed:** indexers read files and call only a fixed list of tools (`man`, `mandoc`, `mdfind`, `mdls`, `brew info`, `git log --name-only`, `dpkg`/`rpm` queries) with fixed arguments, bounded in time. No `--help` on arbitrary binaries.
- **First start:** after the install (or the first time the librarian runs with an empty `knowledge.sqlite3`) a full pass runs in the background, throttled: manuals and apps first (~2,100 man pages, ~40 apps on this Mac: minutes), then settings, then the file map (metadata walk), then usage and file summaries. Progress is a row in Services & Tasks and a `knowledge.progress` event; recall works throughout, over whatever is indexed so far.
- **Kept current:** each indexer re-checks on events (an app installed, `brew` changes seen by the collector's jobs, a file's mtime) and on a slow sweep (`knowledge.sweep_hours`, default 24). Chunks are keyed by `sha256(normalised text)` + model; only new hashes are embedded; orphans are removed. The baseline is versioned, not decayed.

### 4.4 File summaries

- A file qualifies when its **usage score** (weighted Spotlight use count, journal reads, shell mentions, git changes, with recency) passes `knowledge.summary_threshold`, and it isn't on the never-read list, and it is text (or a format with a safe text extractor: Markdown, code, plain text, PDF text via `mdls kMDItemTextContent` when present).
- The summary is a task (plan 20) with profile `file_summary`: provider **Claude by default, a local model when Claude is unavailable** (owner, Dec 13). Output schema: `{what, purpose, key_points[≤5], related_paths[]}`. Budget `tasks.file_summary.calls_per_day` (default 50).
- Re-summarised when the file changes and is still in use; summaries of files whose score fades decay like experience.

### 4.5 Experience and memories

- **Experience documents** (embedded, decaying): episode digests (plan 19 episodes, rule-rendered, no model), Lazy's answers and findings, Lucy's and Luke's turn heads, collector change batches (rule text), task results.
- **Memories are fluid text, not objects** (owner, Dec 13: "memories are not real objects they are text documents from indexing and experience and fluid ... they do not directly relate to the things on the computer that are stored just like my memories are not the same thing as the files on this computer"). A memory is a short text document with a vector, strength, provenance (the experience and indexing it came from) and history. It is **reconstructive**: consolidation and recall may rewrite it, and every rewrite is kept in its history. It is never a pointer to, or a copy of, a file or a live object; it may *mention* things, and the mind may associate it with them, but deleting or changing a file never changes a memory, and a memory is never treated as the current truth about the machine (the collector and the baseline are). The 08 §5.5 columns stay as **optional hints** (`situation_text`, `action`, `effect`, `maturity`, counters) in `state.sqlite3.memories`, alongside a required `text`; nothing depends on them being filled.
- **Hard and soft memories** (owner, Dec 13). **Hard** memories are knowledge that is true by source: the machine baseline (an app's help pages, manuals, settings documentation). They are versioned with their source, never decay, and change only when the source changes. **Soft** memories come from experience: what the owner put in and did, what Lucy, Luke, Lazy and the collector saw. They decay, reinforce, coalesce and fragment. Both live in the same library and are found by the same `recall()`; `hard` is a flag, not a different store.
- **What a memory can be** (all fluid text with a vector, `form` field): an **episode** (something that happened); a **relation** between things ("X tends to break after Y"); a **hypothesis** (a relation not yet tested: `status open|supported|refuted`, with the evidence; a test is proposed through the normal paths, a Decision if it acts on the machine); a **snapshot of a state of mind** (a voice's working set and focus at a moment, kept when a task ends or something notable happened); an **index memory** that points to a collection of memories ("everything about the Docker network setup").
- **Memories point to memories.** Links (`memory_links(src, dst, kind: part_of|about|supports|contradicts|derived_from|follows, weight)`) let a memory point to others; index memories are mostly links. Recall can follow links one hop (`recall(..., expand=1)`), and the mind spreads over them.
- **Coalesce and fragment.** Close memories coalesce into one (§6a.5); a memory that covers several distinct things, or whose parts are recalled separately, **fragments** into smaller memories linked `part_of` to an index memory. Both happen while dreaming, both keep the history.
- **Novelty (doc 23 left this to design):**
  - Memories are grouped into **clusters** by online leader clustering on their vectors: a memory joins the nearest cluster when cosine ≥ `memory.join` (default 0.80), else starts one. Centroids are updated incrementally and recomputed during dreaming (§4.11).
  - A candidate is **novel** by RAG similarity (§6a.2): few similar items already in the store and below `memory.novel` (default 0.72) to every centroid. Novel → new memory, `unverified`. Not novel → it **reinforces** the nearest memory (uses+1, strength up, sources appended). Close memories are later **combined** (§6a.5).
  - Thresholds are settings, tunable only by draft (drafts-only, forever).
- **Ask vs record silently (doc 23 left this to design):** record silently when novel and the effect was verified against `changes`. **Ask "remember this?"** instead when the episode contains an owner preference or rule (pattern list in config: "always", "never", "I prefer", "from now on", "don't …"), or a correction of an existing memory, or when the candidate is novel but its effect couldn't be verified. Asks are capped (`memory.asks_per_day`, default 3) and only in Lucy's or Lazy's conversation, never as a popup.
- **Explicit:** Lazy `remember …`, MCP `remember`, and "remember this" in Lucy/Luke; explicit memories are `pinned` or slow-fading per 08 §5.5.
- **Decay:** `final = rrf + w_r·exp(-Δt·ln2/half_life_kind) + w_i·importance`, with half-lives per kind in config (`knowledge.half_life`: journal 2 d, change batches 1 d, episodes 7 d, memories 30 d, file summaries 14 d after last use; baseline and pinned: none). Retrieval bumps `last_access` (batched). Dreaming (§4.11) archives what falls below `knowledge.archive_floor` (archived, never deleted for memories; experience chunks are dropped, their source stays in `state.sqlite3` until its own retention). **"Decays in favour of what baselines look like":** the `norms` documents are rebuilt during dreaming, so a pattern that has become normal is found through its norm, while its many old observations fade.

### 4.6 `recall()`

```
recall(query: str, kinds: list[str] | None = None, k: int = 10, rerank: bool = False,
       since: float | None = None, agent: str | None = None) -> list[Hit]
Hit = {id, kind, ref, title, text, score, why: "meaning|keywords|both|mind", at, source}
```

1. Embed the query (MiniLM, warm session).
2. Vector top-50 (numpy over the matrix, masked by `kinds`/`since`/`archived=0`) and FTS5 bm25 top-50 (bounded query) in parallel.
3. Reciprocal rank fusion, then the recency/importance boost.
4. Optional cross-encoder rerank of the top 30 (`rerank=True`, used by Lucy's and Luke's planning and Lazy's ASK; off for tasks and routing).
5. When `agent` is given, hits that are active in that agent's state of mind get a small boost (`mind.recall_boost`), and the hits are injected into its activation.

Matrix in memory in the librarian, persisted as an `.npy` snapshot rewritten atomically after each batch (readers never need it). Measured: 2.2 ms at 200k; end to end ~10–20 ms p50. **Engine interface** `knowledge/engine.py`: `add(ids, vecs, meta)`, `remove(ids)`, `search(vec, k, mask) -> [(id, score)]`. `NumpyEngine` now; `SqliteVecEngine`, `USearchEngine`, `QdrantEngine` are drop-ins when needed.

### 4.7 The state of mind (basic structure)

- **Nodes** (`mind.sqlite3.nodes(id, kind, label, ref, created, last_seen, meta)`). `entity` nodes are **perceptions** of the machine as the collector sees it now (they come and go with it); `memory` nodes are the fluid texts above, linked to perceptions only by association: `entity` (process, port, service, container, file, setting, job, host, app; keyed by the collector's identity keys), `episode`, `memory` (by id), `concept`, `idea` (`open|confirmed|dismissed`).
- **Edges** (`edges(src, dst, kind, weight, source, confidence, valid_from, valid_to, created_by)`): structural from the collector (`runs`, `listens_on`, `serves`, `reads`, `contains`), `co_occurs` (same episode or `mind.window_seconds`; Hebbian weight), `similar` (kNN from the vector store, cosine ≥ `mind.similar`), `mentions` (rule-extracted pids, ports, paths, services, setting keys), and model-made `supports|contradicts|derived_from|about` (concepts and ideas only, with provenance). A fact that stops being true gets `valid_to`, never deleted (Graphiti's timeline).
- **Activation** (`activation(agent, node, a, t)`): inputs inject; spreading 2 hops, top 20 neighbours by weight, stop below a threshold; decay computed lazily (`mind.tau_minutes`, 30); hub nodes damped by fan-out and a stoplist in config. **Each agent's working set** = its top `mind.working_set` (40) nodes. Lucy is seeded by collector events, executions and F4 turns; Luke by the journal, plans and the owner's questions.
- **Ideas without a model:** when a working set changes, an entrant that bridges two clusters with no edge between them, or is highly active with little history, becomes an `idea` candidate.
- **Reflection (budgeted, task runner):** triggered by an importance sum, a full candidate queue, or idle. Input: the working subgraph (~2–3k tokens, node ids and one-liners, text marked as data). Output (schema-validated): at most 3 `concept`/`idea` nodes and typed edges, **each citing existing node ids** (unknown ids → rejected and counted). Cluster labelling runs during dreaming (§4.11): label propagation (no model) and one call per new or changed cluster to name it. Cap `mind.reflections_per_day` (default 20) + `mind.labels_per_day` (10). Profile `mind_reflect`: Claude by default, local when unavailable (same rule as summaries; owner may change).
- **The state of mind is the agent's working memory: in front, never queried** (in Beta 2 the wake packet replaces this, and the voices also retrieve and query: 23 and 51, Dec 14) (owner, Dec 13: "the state of mind is what is in the forefront and immediately accessible that does not have to be queried ... the dynamic working memory of lucy and luke"). Each turn of Lucy or Luke starts with its working set already in context: a Claude Code `UserPromptSubmit` hook (plan 19's hook, extended) adds it as context (~500–1,000 tokens: node labels, one-liners, and **pointers**, the ids of the memory clusters and concepts behind each item), so the agent never has to ask for it. `mind(query)` and `recall()` remain for going deeper.
- **Anticipation** (becomes forecasts in Beta 2, 51 mechanism 13)**:** between turns the mind loop predicts what will be needed next: it spreads activation from the current inputs and the recent trajectory of the working set, and **prefetches** the top recall hits for the predicted nodes into a small `anticipated` tier (`mind.anticipate`, default 10 items), so they are already in front when the turn comes. Measured by how often an anticipated item is used.
- **Semantic jumps:** spreading follows not only graph edges but also vector neighbours (`similar` kNN from the vector store, computed on the fly for active nodes), so activation can jump to a concept with no recorded link. A jump that is used becomes a `similar` edge (Hebbian).
- **Sharing:** a bus topic `mind.share` carries `{from, to, nodes: [ids], reason}`, pointers only; the receiver injects them at `mind.share_gain` (0.3), tagged with the sender. **An idea is confirmed only by independent evidence (collector or owner), never because the other agent cited it.**
- **Everything in the mind is a record.** An actionable idea becomes a Decision through the normal paths (a draft, or a handoff Luke → Lucy).
- Measures (recorded for the research track): working-set recall (were the next request's entities already active), rejected-citation rate, owner-rated idea usefulness, growth vs cap, calls per day, tick p95 < 100 ms.

### 4.8 Who sees what

| Reader | Gets |
|---|---|
| Lazy | recipe `lazy_answer` gains sources `recall` (top 5, meaning+keywords, no rerank) and `memories` (matching memories); `remember …` and `forget …` commands |
| Lucy (F4) | MCP tools below; recipe sources `recall`, `mind.working_set` (agent `lucy`) |
| Luke (CC slot) | the same tools as Lucy, voice `luke` (both can plan and execute, §4.12) |
| Tasks | `recall` as a catalog `read` tool, grantable |
| Owner | Control (below), `lucytop.py --recall "<query>"`, `--knowledge status|reindex [indexer]`, `--mind show [lucy|luke]` |

**MCP tools** (catalog grades): `recall` (read), `mind` (read), `remember` (light), `pin` (light), `forget` (light: archives, never deletes; from Beta 2 the owner's forget erases, 23 Dec 14). **Adding them to `ALLOWED` is a security-list change for the owner to approve (§7).**

### 4.9 Lucy Control (interim, before the rebuild)

- **Services & Tasks** gains rows: `Librarian` (alive, embedder and model, vectors, last pass, indexing progress, `g` re-index, `o` on/off), one row per indexer (count, last run, errors), `Mind` (nodes, edges, ideas open, reflections today/cap).
- **Settings:** the `knowledge.*`, `memory.*`, `mind.*` keys; thresholds editable only by draft.
- **The Knowledge section (6) and the Mind window** come with the rebuild (design 28) and the Mind design. Until then `--mind show` and `--knowledge status` give text views in leaf.

### 4.10 Settings, dependencies, install

- **Dependencies (owner-approved):** `numpy`, `onnxruntime`, `tokenizers` added to `pyproject.toml`; `--upgrade` installs them into the venv.
- **Model files:** all-MiniLM-L6-v2 ONNX + tokenizer (and, for rerank, ms-marco-MiniLM-L-6 ONNX), downloaded by the installer only after a yes, from a pinned URL, checked against pinned sha256 values in `config/lucytop.yaml` (`knowledge.models.*.sha256`; empty pin = refused), into `<data_dir>/models/`. Without them the librarian runs keyword-only and says so.
- **Ollama switch:** `knowledge.embedder: minilm|ollama|none`; `ollama` uses the provider registry (plan 20) and `knowledge.ollama_model`. Every vector stores `model` and `dim`; a switch builds new vectors beside the old and swaps when complete. The re-embed is a `model` Decision (spends time and compute).
- **New settings blocks:** `knowledge.*` (roots, exclusions beyond the code list, budgets, half-lives, thresholds, threads, sweep, recall wait), `memory.*` (join, novel, asks), `mind.*` (tick, tau, working set, gains, caps). All in `config/lucytop.yaml`, schema and README.

### 4.11 Dreaming: continuous memory upkeep

Owner, Dec 13: "not every night this is a realtime process that is always happening to optimize memory storage but can be done when idle... something akin to dreaming". Memory upkeep has two speeds, never a nightly batch:

- **Awake (always, in real time, no model calls):** each new item is embedded, checked for novelty, linked into the mind, and its memory cluster checked for an obvious merge candidate (queued, not merged yet). Decay is computed when read. Cheap: milliseconds per item.
- **Dreaming (whenever the machine and the owner are idle):** the librarian works through a queue of small, interruptible steps, each a few seconds or one budgeted model call:
  1. merge close memories into consolidated ones (§6a.5);
  2. recluster and recompute centroids; relabel new or changed concepts;
  3. reflect on the state of mind (§4.7): ideas from bridges, concepts, contradictions;
  4. rebuild `norms` from history; fold old observations into them;
  5. archive what decayed below the floor; prune the mind under its cap; compact vectors;
  6. re-summarise files that changed and are still used; catch up any indexing.
- **Idle means:** no owner input in any LucyTop pane or terminal for `dream.idle_minutes` (default 5; from tmux client activity and plan 19's journal), system CPU below `dream.cpu_max` (default 30%), on AC power on a laptop (`dream.on_battery: false`), and not paused (F12).
- **Waking:** any owner input, a Lucy or Luke turn, or CPU over the limit stops dreaming **between steps** (the step in hand finishes or is abandoned within `dream.wake_ms`, default 500); no step holds a lock the awake path needs.
- **Budgets:** model calls while dreaming count against each task's daily budget and `dream.calls_per_hour` (default 20). A long idle spell (overnight) simply lets the queue drain further; nothing is scheduled for night.
- **Visible:** the Librarian row shows `awake` / `dreaming: <step>` / `waiting for idle`, with the queue length; `--knowledge status` shows the same; each finished dream step publishes `dream.step` (the Mind window will replay them later).

### 4.12 The inner monologue: thinking beyond the context window

Owner, Dec 13: "have self talk pubsubs for lucy and luke so that the context window is not a limiting factor" and "like an inner monologue except that lucy and luke are inner monologues for the control plane".

- **One mind, two voices.** The state of mind belongs to the control plane, not to either agent. Lucy and Luke are its two inner voices. **The owner can talk to either directly; both can plan and both can execute** (owner, Dec 13), with the same tools and approvals. They have **primary roles** (Lucy acts and controls, Luke plans and advises) and a **relationship**: **Luke generally tells Lucy what to do** (a handoff) and executes himself only when the owner explicitly asks him to; Lucy asks Luke for a plan when the work is long. Neither is locked by code; the relationship lives in their prompts.
- **Each voice also has its own focused monologue** (owner, Dec 13: "an inner monologue relevant to their specific function that is more detailed like a focused memory for a task, a context monologue so they can stay grounded"): bus topic `focus.lucy` / `focus.luke`, private to that voice, detailed and **per task** (entries carry a `task` key: what it is doing, the steps done, what it is waiting for, the facts it relies on). It is the voice's grounding: it keeps the current task straight across turns, compactions and restarts. A task's focus closes when the task ends and becomes experience (embedded, decays). The other voice sees only its head line in the shared monologue.
- **One shared monologue between them:** bus topic `mind.monologue`, every entry tagged `voice: lucy|luke`. A voice speaks through an MCP tool `note(text)` (light, pre-allowed with the others in §7) and through the `Stop` hook (the head of the turn's last assistant text). Entries are journaled (source `lucy-claude`, kind `finding`), embedded and fed into the mind like any experience.
- **Each voice hears the monologue.** The tail of the monologue (`mind.monologue_tail`, default 12 entries, both voices, newest first, own entries in full and the other voice's as one-liners with pointers) is part of every turn's context, so the plane thinks as one: Lucy hears what Luke is planning, Luke hears what Lucy just did. Direct requests between them still go through `mind.share` and the handoff topics.
- **The context window stops being the limit:** each turn's context is **assembled, not accumulated** (superseded by the wake packet, 51): the voice's working set and anticipated tier (§4.7) + **its focused monologue for the current task** + the shared monologue tail + its pending handoffs. When Claude Code compacts or a session restarts, a `SessionStart`/`PreCompact` hook re-seeds the voice from these. Long work continues across sessions from the monologue, not from a transcript.
- **Two voices agreeing is not evidence.** The anti-echo rule stands: an idea is confirmed only by the collector or the owner, never because the other voice said it too.
- The monologue is a record; it changes nothing. No model calls of its own.

### 4.13 The bus and containers

- **The pub/sub is LucyTop's own** (plan 19): the store's `events` table is the durable outbox, and a small server inside the collector pushes matching events to subscribers over a Unix socket (`<data_dir>/bus.sock`, 0600), with resume-from-id and a polling fallback when the server is down. No broker, no port, no container. Measured needs (a few hundred events a minute at most) are far below what it handles.
- **Swap points, not containers, now.** The bus has one interface (`publish`, `subscribe(patterns, after)`) and the vector engine one (`engine.py`). If scale or several machines (Stage 6) ever need it, a NATS or Redis bus and a Qdrant vector server can run **in containers managed from Lucy Control** (the Docker jobs already exist) behind those same interfaces, without changing callers. That is a later design; nothing here needs a container.

### 4.14 Guarded self-modification: learning to be better

Owner, Dec 13: "guarded self-modification for the memory management and state of mind with the ability to revert or start from a checkpoint in case of drift in prompts ... the idea is to learn how to be better ... the librarian has use of the meta prompter to modify how it handles the memories". **The one exception to "drafts only, forever"**, boxed in:

- **Scope (a list in code, `knowledge/selfmod.py`):** only the prompts and tunables of memory management and the state of mind: `memory_propose.md`, `memory_coalesce.md`, `memory_fragment.md`, `file_summary.md`, `mind_reflect.md`, `mind_label.md` (the built names, plan 35 ruling Q2: `memory_coalesce` and `memory_fragment` replace `memory_consolidate`, and there is no `episode_digest`), and the settings `memory.*`, `mind.*` thresholds and weights within ranges fixed in code. Nothing else: never Lucy's or Luke's own prompts, tools, `ALLOWED`, sandbox flags, budgets, providers, the never-read list, or anything on the machine.
- **Conservative by design** (owner, Dec 13: "the librarian should be conservative on changing the rules and prompts of memories management to not overfit a current set of tasks"):
  - a candidate is judged not only on recent work but on a **held-out probe set**: fixed recall and summarisation probes drawn across the whole history and all kinds of work (`selfmod.probes`, refreshed slowly), so a version that helps this week's tasks but hurts older ones is rejected;
  - the trial must span at least `selfmod.trial_days` (default 3) and several kinds of task, not just a run count;
  - small steps: one prompt or one tunable per trial; tunables move at most `selfmod.max_step` of their range;
  - a cooldown per prompt (`selfmod.cooldown_days`, default 7) and at most `selfmod.max_per_week` (default 2) promotions overall (both removed, 23 Dec 14: no count limits, paced by evidence);
  - the margin to promote is higher than the margin to roll back.
- **Who:** the librarian, through the Meta Prompter. It measures continually (below), asks the Meta Prompter for a better version when a measure drifts past `selfmod.review_threshold`, and runs the result through the trial.
- **Trial, then promote:** a candidate runs on `selfmod.trial_share` (default 20%) of the work beside the current version until `selfmod.trial_min` runs (default 50). It is promoted only if its measures beat the current version's by `selfmod.margin` and none of the guard measures got worse; otherwise it is discarded with its numbers.
- **Measures:** recall speed (p50/p95), working-set and anticipation hit rates, fragmentation of the memory store (memories per cluster, near-duplicate rate, singleton share), complexity (tokens per memory, prompt length, calls per day), schema-valid rate, rejected-citation rate, reuse of memories, owner corrections.
- **Drift watch and automatic rollback:** after promotion the measures are watched for `selfmod.watch_runs` (100); a drop past `selfmod.rollback_margin` rolls back to the previous version at once, recorded with the evidence.
- **Checkpoints:** every promoted version is a numbered version (`versions` kind `selfmod:<name>`). A **checkpoint** is a named snapshot of all self-modifiable prompts and tunables together (`selfmod.checkpoint_every`, default after each 5 promotions, plus manual). The owner can, from Lucy Control or `lucytop.py --selfmod`: see every version with its numbers and diff, **revert** one prompt, **restore a checkpoint** (all of them at once), or **freeze** self-modification (switch `selfmod.enabled`).
- **Visible:** each promotion and rollback is an Activity entry and a `selfmod.*` event; the Meta Prompter lists them as decided items (✓ self-applied, ↺ rolled back), so the owner can always see what changed and why.

## 5. Constraints

- Drafts only, forever. Memories, ideas, concepts and summaries are records; nothing changes behaviour without a Decision.
- Never freeze: recall is bounded (`knowledge.recall_wait`), panes read on Control's pool, indexing is throttled and pausable.
- Security in code: the never-read list, the fixed tool list for indexers, masking, the citation check for model-made edges, the anti-echo rule, the `ALLOWED` additions.
- Discover, don't hard-code: roots, man paths, app folders and Help Books are discovered; per-OS indexers.
- Model calls only through the gateway with budgets; no metered fallback unless the profile allows it.
- Tests use scratch data folders, fake man pages/apps/plists, a tiny deterministic fake embedder (hash → vector), and never read the owner's HOME.

## 6. Left to the builder

- Chunk sizes per document kind (start ~256 tokens, sections for manuals).
- The usage-score weights (start equal, tune by observation).
- Text extraction for PDFs beyond Spotlight's text.
- The exact FTS5 query bounding rules.
- Socket message framing for the recall service (follow plan 19's bus).

## 6a. Settled after the builder check (design partner's calls, items 2, 5 and 6 per the owner)

1. **Lucy and Luke before the rebuild.** The mind keeps two activation views from the start, keyed by pane slot as in plan 19: `lucy` (C, F4) and `luke` (the CC slot, today's Lucy Claude · Control). `mind.share` runs over plan 19's bus between them. `ALLOWED` stays one shared tuple until the rebuild (28) gives Luke its own read-only profile; §4.8's "Luke: recall and mind only" applies from then.
2. **Memory proposer: novelty by RAG similarity, not rules** (owner, Dec 13: "memories should not be just rules it should be decided by something novel that does not have a lot of similar examples which can be judged by RAG similarity"). Every experience item the librarian embeds (episode digests, findings, Lucy/Luke/Lazy turn heads, change batches, task results) is a candidate. It is **novel** when the vector store holds fewer than `memory.novel_min_neighbours` (default 3) items of the same kind family with cosine ≥ `memory.novel_similarity` (default 0.75), **and** it is below `memory.novel` to every memory cluster centroid. Novel → the task `memory_propose` (profile `memory`, Claude by default, local when unavailable, budget `tasks.memory_propose.calls_per_day` default 30) writes `situation_text`, `action`, `effect` from the item and its context; not novel → the nearest memory is reinforced. A **verified effect** (a matching change in `changes` within `memory.effect_window`, 10 min) is not a gate: it raises the memory's confidence, and its absence on an action is one of the reasons to ask instead of recording silently (§4.5).
3. **"Remember this?" path.** No Decision (a memory is a record, not a change). The librarian queues the question as a pending ask (`memory_asks` table in `state.sqlite3`); the recipe/brief source `memory.asks` puts at most one pending ask into Lucy's or Lazy's next turn context, and the agent asks in its own words. The owner's answer goes through `remember` (yes) or `dismiss_ask` (no). Unanswered asks expire after `memory.ask_ttl_hours` (24).
4. **The librarian is its own supervised child**, not threads inside the task runner: scope `librarian` (`--collector run --scope librarian`), its own lock and heartbeat, started by the same `Supervisor` as `tasks` (plan 20 Task 6 generalised to a list of children), its own on/off (`knowledge.enabled`). It holds the embedder, the indexers, the recall socket and the mind loop. **Explicit `remember`, `pin` and `forget` write `state.sqlite3.memories` directly** (as records, journaled); the librarian embeds new or changed memories on its next pass, so nothing is lost while it is down.
5. **Memories combine** (owner, Dec 13: "memories should be able to be combined to make remembering more efficient and compressed"). Consolidation is continuous (§4.11): each new or reinforced memory checks its cluster at once, and dreaming sweeps the rest; it finds memory clusters whose members are close (cosine ≥ `memory.merge_similarity`, default 0.85) and, when a cluster has at least `memory.merge_min` (3) members, the task `memory_coalesce` (built name, plan 35 ruling Q2; its budget is in `config/data/tasks.yaml`) writes **one consolidated memory** that keeps what is common and the useful exceptions. The new memory takes the sum of uses and successes, the union of sources, the highest maturity; the originals are archived with `supersedes` pointing to it (never deleted, history kept). Pinned memories are never merged away (they may be merged *into*, and stay). The state-of-mind `memory` node moves to the consolidated id, edges carried over.
6. ~~drafts only~~ superseded by §4.14 (guarded self-modification). **The summarisation prompts are managed through the Meta Prompter** (owner, Dec 13: "the prompts for these summarizations can be self managed by the meta prompter"). `memory_propose.md`, `memory_coalesce.md`, `memory_fragment.md`, `file_summary.md`, `mind_reflect.md` and `mind_label.md` (the built names; there is no `episode_digest`) live in `config/prompts/` with front matter `meta: true`. Each run records measures (schema-valid rate, rejected-citation rate, later reuse of the memory, owner corrections). The Meta Prompter reviews these on its own when a measure drifts past `meta.review_threshold` and **proposes** an improved prompt as a draft with the evidence; it applies only when the owner approves (drafts only, forever).
7. **Scope against 08 §5.5.** In Stage 4: retrieval, memories with novelty/decay/reinforcement, maturity transitions (unverified → repeated after `memory.repeat_uses` reinforcements → established after `memory.established_successes` verified successes), and `knowledge/context/*.md` plus `knowledge/recipes/*.yaml` **indexed as sources** (read-only; files are the source of truth). **Deferred to Stage 5 (learning loops):** Tier 1 shortcuts and their promotion Decisions, migrating `lazy_optimize` output and runbook recipes into `knowledge/recipes/`, memory export to files.

## 7. Calls for the owner

1. **Approve design 26** as written.
2. **`ALLOWED` additions:** `recall`, `mind` (read) and `remember`, `pin`, `forget`, `note` (light) pre-allowed for both voices.
3. ~~Self-modification~~ decided: guarded (§4.14).
4. **Reflection provider:** Claude by default, local when unavailable, same as file summaries (§4.7)?
5. ~~macOS privacy protection~~ **Decided (owner, Dec 13): per-folder access (B).** The librarian reads Documents, Desktop and Downloads after macOS's one-time per-folder prompt; Mail, Messages and other apps' data stay blocked by macOS. If no prompt can appear for the background process, the Librarian row shows "needs access to <folder>" with the System Settings path, and that folder is skipped (map and usage still cover the rest). Full Disk Access is never requested.

## 8. Baseline build first (owner, Dec 13: "we can work on this later but we need a baseline build in")

**Stage 4a, the baseline build** (one plan):
- Dependencies and pinned model download; MiniLM embedder; `NumpyEngine`; `knowledge.sqlite3`; the librarian as a supervised scope with its own lock and switch; the recall socket with the FTS5-only fallback; `recall()` with hybrid search, RRF and the recency/importance boost (no rerank).
- Indexers (macOS): `manuals`, `apps`, `settings` (masked), `filemap` (metadata), `usage`, `files` (summaries of frequently used files, budgeted), `lucytop`; the never-read list and fixed tool list; first-start pass with progress; per-folder access handling.
- Memories: fluid text, `hard`/`soft`, `form` (episode, relation, hypothesis, snapshot, index), `memory_links`; explicit `remember`/`pin`/`forget`; automatic by RAG novelty + `memory_propose`; reinforcement; decay; coalescing while dreaming.
- Dreaming: idle detection, wake on activity, the step queue with coalesce, archive, catch-up indexing and re-summaries.
- The state of mind: nodes, edges (structural, `co_occurs`, `similar`, `mentions`), activation and a working set per voice, injected each turn by hook; the shared monologue and each voice's focus monologue (`note`, hooks, re-seeding after compaction or restart).
- Control rows (Librarian, indexers, Mind) and CLI (`--recall`, `--knowledge`, `--mind show`); MCP `recall`, `mind`, `remember`, `pin`, `forget`, `note` pre-allowed for both voices.

**Stage 4b, refined with the owner later:** anticipation and semantic jumps; bridge ideas, reflection and concept labels (Claude by default, local when unavailable); fragmenting; hypothesis testing; state-of-mind snapshots on notable events; `norms`; **guarded self-modification with checkpoints (§4.14)** (until then the memory prompts are `meta: true` and improve through Meta Prompter drafts); rerank; the Ollama embedding switch; Linux sources (27); the Mind window and the research track.

