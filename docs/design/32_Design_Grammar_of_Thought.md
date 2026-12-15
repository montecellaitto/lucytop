# 32 · Design note: a grammar of thought

*Dec 13 2026, design partner. Status: **approved for the beta by the owner Dec 13 2026** (see §10). Source: the owner's paper* Narrative Databases *(2025-03-13): turn structured data into unambiguous statements a model reads directly; a case-marked grammar (Latin declensions) so each term carries its role; the relations is-a, has-a and part-of; actions, possession and context. Decisions in 23 ("An internal grammar of thought"):*
- *one grammar for storage, chains and the voices ("all to all");*
- *a fixed formal core plus open verbs, each used "where it fits".*

**How this relates to the other papers:** 32 is the grammar of thought. 31 is the overview paper, 33 the mathematics (§7–§8 formalise this note: `may_act`, closure, contradiction, the hypothesis cap), 45a the parameter evidence, 45b the theory mapping, and 47 the complete account of how the mind works. Doc 23 wins over all of them.

> **Updated Dec 14 (see 23).** The grammar itself is unchanged and built. What changed around it:
> - **Streams, not one monologue.** Each voice writes only its own stream (Lucy, Luke, and the librarian as a third voice, metacognition), the owner speaks into an owner stream ("You") through owner-only doors, and all three voices hear all streams. Where this note says "the monologue", read "the streams".
> - **Stream and bus have different roles.** A stream is the narrative voice that guides attention (intentions, noticing, reasoning, where focus goes next). Acts (recall, writes, proposals, Decisions, handoffs, tool calls) are bus events attributed to the voice. Statements appear in both.
> - **Analogies and examples** are statements: `x like y {because: …}` and `x example_of y`, always hypotheses, never `may_act` (23 "Abstraction, analogy and examples"; core relations on feature/p42, `grammar.HYPOTHESES_ONLY`).
> - **Fixed truths.** The owner's fixed parts of Stacks pages are owner statements: hard, `may_act`, and they don't decay. A trusted collector fact that contradicts one changes nothing by itself; it comes to the owner as a Decision (23 "Fixed parts of pages"). Other page text stays `from: doc:<path>` hypotheses (§12).
> - **Consensus is not evidence.** When Lucy and Luke agree in the conversation with the owner, that settles what to do, never what is true (§6). The librarian's ideas, including those triggered by surprise, are hypotheses (23; 45b item 5).
> - **Links are weak.** A link is a reference written in the text (`[[memory:<id>]]`, `[[stack:<page>]]`); connection is semantic and is realised in the state-of-mind graph, the streams and attention. There are no stored link records beyond the mind's edges (23 "Links are weak").
>
> **Superseded in part by 51 / 23 (Dec 14).** The grammar stays as the readable form of statements (51 §5). What changed around it: confidence (evidence or the owner only, never repetition) and accessibility replace decayed strength, so remembered is not true; contradiction by recency becomes validity in time (a fact holds until something newer replaces it, the owner's words carry their date); the wake packet replaces the fixed per-turn context; the owner's forget erases a statement's source and every derived item that cites it (tombstones without content), the one exception to "never deleted".

## 1. The idea in one paragraph

Every thought in LucyTop is a **statement** with two faces:
- a **narrative face**: a plain sentence, always present, embedded and read by the model;
- a **formal face**: role-tagged terms, optional and partial, that code can test exactly.

The collector, the indexers, the librarian, the chains and the two voices all read and write statements. The formal face is used where exactness matters (chains, conditions, anything that acts). The narrative face and the model are used where context and meaning matter (interpreting, connecting, answering).

## 2. The statement

| Field | Meaning | Case (paper) |
|---|---|---|
| `text` | the narrative face, always present | — |
| `rel` | the relation: a core relation or an open verb | the verb / `[action]` |
| `subj` | who or what the statement is about, or who acts | nominative `*` |
| `obj` | what is acted on or related to | accusative |
| `of` | possession: whose | genitive `<>` |
| `for` | on whose behalf | dative `?` |
| `from` | **evidence and means**: the collector reading, index, tool or owner it came from | ablative `%` |
| `in` | context: host, project, voice, perspective | (added) locative |
| `when` | time, and tense: `was`, `is`, `will` | (added) |
| `not` | negation | `!` |
| `conf` | confidence 0–1 | — |
| `status` | `fact`, `hypothesis`, `confirmed`, `contradicted`, `retired` | — |

- **Terms** are entity ids (the mind's nodes: a process, a port, a file, an app, a memory) or literal values with their field context (the paper's `^`: `port 5432`, not a bare `5432`).
- **Order doesn't matter.** A statement is a set of role-tagged terms, as in Latin. Merging two statements about the same subject is a union, and splitting one is taking subsets.
- **Compact notation** for logs, the streams and prompts, one line each:
  `postgres is_a database {from: collector@12:01, in: host:local, when: is}`
  `lucy restarted nginx {for: owner, from: journal#4812, when: was}`

## 3. The vocabulary: a formal core plus open verbs

- **Core relations** (a constant in code; chains rely on them):
  - `is_a`, `has`, `part_of`, `same_as`;
  - possession through `of`;
  - the existing memory links: `about`, `supports`, `contradicts`, `derived_from`, `follows`;
  - the structural edges design 26 already plans: `runs`, `listens_on`, `serves`, `contains`;
  - *(added Dec 14, Beta 2, plan 42 T4b)* `like` and `example_of` for analogies and examples, hypotheses only.
- **Open verbs:** any other verb phrase (`restarted`, `depends_on`, `slows_down`, `bounced`). The model supplies their meaning from context.
- **Clustering:** while dreaming, the librarian groups open verbs that mean the same thing and maps each group to a core relation or a canonical verb. A mapping is a soft statement (`bounced same_as restarted`). Chains use only core relations, plus mappings the owner approved in Decisions.

## 4. Where it is used ("all to all")

| Use | What changes |
|---|---|
| **The mind** (plan 29 Task 10) | Its `edges` already carry `kind, source, confidence, valid_from/valid_to, created_by`. They become statements: `kind` → `rel`; add `of`, `for`, `in`, `not`, `status` and `text`. Perceptions from collector rows are written as statements with `from: collector`, so the collector "narrates" like the paper's `narrate()`. |
| **Memories** (plan 29 Task 8) | A memory keeps its text and gains zero or more statements (its formal face). `memory_links` are statements between memories. Forms map on cleanly: a `relation` memory is a statement, and a `hypothesis` is a statement with `status: hypothesis`. |
| **Indexers** (plan 29 Tasks 4–5, already built) | A small follow-up adds certain statements from structured sources: an app `is_a` application with its category; a setting `part_of` an app; a file `part_of` a project; a manual `about` a command. They're hard, `conf` 1, and give `kind_of` its taxonomy. |
| **Chains** (plan 20 Task 12) | New condition operators, answered from statements with no model call (§5), and a read tool `facts(pattern)`. |
| **The voices** (plan 29 Tasks 11–12) | `note()` and `remember()` accept optional statements next to the text. Luke's handoff carries the plan's key statements. The per-turn context (from Beta 2, the wake packet; doc 51) shows the working set as narrative lines, followed by compact statements for the items with a formal face. |

## 5. New chain operators

They're answered only from statements whose status is `fact` or `confirmed` (§6), and they never call a model:
- **`kind_of`:** `${x} kind_of 'database'`. Follows `is_a` (and approved `same_as`) transitively, up to 6 hops. This is the paper's watercraft example, answered by a taxonomy instead of a guess.
- **`has`:** `${container} has 'port 5432'`.
- **`part_of`:** `${file} part_of ${project}`, transitive up to 6 hops.
- **Possession paths:** `${container}'s port` follows `has` and `of`, not only JSON keys.
- **`about`:** semantic closeness through the local embedder, from plan 29. It's the only operator that's fuzzy by meaning, so it is allowed in conditions but never as the sole guard on a heavy step.
- **Quantifiers** over a list: `any`, `all`, `count`, e.g. `count(${containers} where it kind_of 'database') > 2`.
- **Context and tense:** `… in host:gpu-box`, and `was` / `is` against history and the latest reading.
- **`facts(pattern)`** (read tool): returns the statements matching a role pattern, e.g. `{rel: restarted, obj: postgres, when: was}`.

## 6. Truth: what may act

- **Who writes statements:**
  - The collector and indexers write `fact` statements, from evidence.
  - The owner writes `fact`, including the fixed parts of Stacks pages (23, Dec 14).
  - The voices and the model write `hypothesis`, with a confidence.
- **Confirmation:** a hypothesis becomes `confirmed` only through a statement whose `from` is the collector, an index or the owner. Two voices agreeing confirms nothing (design 26's anti-echo rule, now a grammar rule on `from`). This holds for the consensus in the group chat too (updated Dec 14, see 23): an `agreed` between Lucy and Luke starts work; it never confirms a statement.
- **Contradiction:** a newer `fact` that contradicts an older one sets the old one's `valid_to` and marks it `contradicted`. It is kept, never deleted.
- **Acting:** a chain step, condition or Decision acts only on `fact` or `confirmed` statements. The model's common sense interprets and proposes; it never authorises.

## 7. Fitting it before the beta

Most of the work lands in tasks that **aren't built yet**, so it changes their content rather than adding a stage:

| Plan / task | Status | Change |
|---|---|---|
| 29 · new Task 7b `knowledge/grammar.py` | new, small | the `Statement` type, the core relations, the compact notation (parse and render), validation, and `match(pattern)`. Pure code with no model and no I/O. It comes first in plan 29's remaining sets. |
| 29 · Task 8 Memories | not built | memories gain statements, and `memory_links` stored as statements |
| 29 · Task 10 State of mind | not built | edges become statements (§4); perceptions narrated |
| 29 · Task 11–12 Monologues, tools | not built | `note`/`remember` accept statements; the context shows compact lines; read tool `facts` |
| 29 · Task 9 Dreaming | not built | one step: cluster open verbs and propose mappings |
| 29 · Tasks 4–5 Indexers | built | a small follow-up: emit the structured statements in §4 |
| 20 · Task 12 Chains | not built | the operators in §5. `kind_of`, `has`, `part_of` and `about` need plan 29, so they validate only once its store is present, and are refused cleanly before that |

- **Estimate:** one small new task plus additions to six unbuilt tasks. At the current pace that's roughly **half a day more** on the beta.
- **Risks:** the plan 29 track is paused until plan 20 merges, so this doesn't slow plan 20. The open-verb clustering is the fuzziest part, and could slip to after the beta without breaking anything.

## 8. Not in the beta

- Parsing free prose into statements automatically. In the beta, statements come from code (the collector, indexers) or from tools the model fills in with explicit fields.
- Lucy and Luke speaking *only* in statements. They keep speaking prose, with statements attached.
- Tenses beyond `was` / `is` / `will`; clauses and gerunds (open in the paper too).
- A visual ontology view (it would fit the rebuild's live views, design 28).

## 9. For the owner

1. Does §2 (the statement and its cases) capture the paper's grammar as you intend?
2. Put it in the beta (§7), about half a day more, or keep it for right after?

## 10. Owner's answer (Dec 13)

> "go into beta but everything can always fall back to straight human language this helps be flexible and fast and less ambiguous while still human translatable and few tokens ... they dont have to be the exact symbols do whatever makes sense ... a stream of consciousness should be able to be read now instead of an llm blackbox"

- **In the beta**, as §7.
- **Plain language is always a valid statement.** A thought may be text only: the formal face is optional everywhere. Nothing requires a statement to parse, and a tool that receives a statement it can't parse keeps it as narrative.
- **Notation:** whatever reads best. The compact form in §2 (`subject relation object {role: value}`) is the choice: short, few tokens, and readable without a key. No special symbols.
- **The stream of consciousness is readable now.** The plane's thinking is never a black box. Every thought is a line the owner can read, follow and search:
  - **What it shows:** stream notes, focus notes, statements written by any source, working-set changes, shares between voices, hypotheses raised, confirmed or contradicted, dreaming steps and memory proposals.
  - **The line format:** `time · voice/source · compact statement or sentence · from`, one per line, as text.
  - **Following it live:** `lucytop.py --thoughts [--voice V] [--since 30m] [--follow]` (shown as a chat by speaker; `--raw` as written). It reads the bus and the journal, and never calls a model.
  - *(Updated Dec 14, see 23.)* The speakers are Lucy, Luke, the Librarian and You (the owner stream). Acts show on the bus, not in the stream. The voices' own lines are condensed by default and expanded on disagreement, low confidence or surprise (45b item 6, Beta 2); what the owner sees is still the text as written, never a model summary. The Bus pane shows the librarian's rule-based summaries of collector activity; raw collector events stay one key away.
  - **In the window:** as a live view (`<data folder>/views/thoughts.md`, under leaf `--watch`), and as a row in Lucy Control.
  - **Shown as written:** masked as everything else is, and capped per line. Nothing is summarised by a model before the owner sees it.

## 11. From SQL results to statements and narratives (owner, Dec 13)

> "the suggested grammar can be used to make statements from sql queries and go to narratives for memories as well"

This is the paper's `narrate()`, made general:
- **Narrators.** `narrate(rows, mapping) -> list[Statement]` turns the result rows of any SQL query into statements. The **mapping** is data: which columns are the subject, which give the relation and object, and which fill `of`, `for`, `in` and `when`. Field context is kept, so a value carries its column (`port 5432`, not `5432`). Joins work, as in the paper's employee × sales example: one row yields several statements, e.g. `ismael sold shoes {for: alice, when: was, value: $59.99}`.
- **Where the mappings live.** `config/data/narratives.yaml`, one entry per source:
  - LucyTop's own stores: `latest`/`history`/`changes` rows per collector job, the journal, Lazy's catalog;
  - any other SQLite or SQL result a tool or chain reads later.
  
  An unmapped result falls back to one plain sentence per row (`column is value, …`), so nothing is lost.
- **Into memory.** Narrated statements feed the state of mind (perceptions as `fact` statements `from:` the query). Their narrative face becomes candidate text for memories, judged by the same novelty rule. A memory built from query results keeps its statements as its formal face, and its `from` names the query and the time.
- **Into chains.** A chain step can narrate a read tool's rows and then test them with the grammar operators.
- **No new SQL access.** Narrators only read results that existing read tools and stores already provide, masked as usual. Nothing gets a new way into a database.

## 12. One grammar for recipes, Markdown and tools (owner, Dec 13)

> "this can be used as the grammar of recipes along with mds and the tools"

The same statements describe what LucyTop **can do** and **knows how to do**, not only what it sees:
- **Tools.** Each catalog tool is described by statements generated from the catalog in code, never hand-written: `restart_service is_a tool {grade: heavy}`, `restart_service acts_on service`, `restart_service needs name`, `recall produces hits`.
  - The voices can find a tool by meaning (`recall`) or by role (`facts({rel: acts_on, obj: service})`).
  - A chain can check that a step's tool fits its input (`${x} kind_of service` before `restart_service`).
  - The grade stays the authority; the statements only describe it.
- **Recipes.** Context recipes, runbook recipes and chains share one form: a recipe is a named sequence of steps, and each step is a statement:
  - `lazy_answer has source recall {k: 5}`;
  - `fix-port-clash follows find-listener`;
  - `step 2 uses stop_process {for: owner}`.
  
  A chain is a recipe that runs. A runbook recipe is one written for the voices to follow. Either can be turned into the other by proposing it, which goes through Decisions.
- **Markdown.** Any `.md` document (runbook, prompts, plans, design docs, notes) may carry statements inline, in a fenced block or as plain compact lines:

  ```statements
  collector part_of lucytop
  librarian runs as collector scope librarian
  ```
  
  The indexers read these as `fact` statements `from:` that document (hard, versioned with the file). Everything else in the document stays narrative, as always. Documents without statements lose nothing.
- **What it buys:** the voices see tools, recipes, docs and the machine in one language. `facts` and `recall` search all of them together, and the state of mind links a recipe to the tools it uses and the things it acts on.

## 13. Any structured source, not only SQL (owner, Dec 13)

> "it doesn't just have to be SQL it can graphql neo4j elastic REST APIs the concept stands that these are all able to be expressed as this pseudo code and narrative grammar"

The narrator is source-agnostic. A result is a list of **records** (nested dicts and lists, as JSON), and a mapping names roles by **path** (`owner.name`, `items[].port`). Each source kind only needs a small shape adapter:

| Source | Records | Natural mapping |
|---|---|---|
| SQL (SQLite, Postgres…) | rows, joins | columns → roles (§11) |
| REST / JSON APIs | response bodies | paths → roles; arrays become several statements |
| GraphQL | the `data` tree | the query's own nesting gives subject and possession (`repo's issues`) |
| Graph databases (Neo4j, Cypher results) | nodes and relationships | node labels → `is_a`, relationship types → `rel`, properties → roles: the closest fit, almost one-to-one |
| Search engines (Elasticsearch, OpenSearch hits) | `_source` documents plus score | document fields → roles; the score → `conf` |
| Logs, CSV, YAML | lines and fields | fields → roles |

- **One function:** `narrate(records, mapping)` covers them all. `narrate_rows` is the SQL case. An unmapped record falls back to plain sentences, as in §11.
- **The mapping language is the grammar itself:** a mapping is a template statement with paths in it, e.g. `${name} is_a ${kind} {in: ${host}, from: ${source}}`. Mappings are written in the same compact form as everything else.
- **Access stays where it is.** LucyTop itself reads only its own stores in the beta. External databases and APIs come through tools or plugins later, each with its own approval. The narrator adds a way to *read* their results, never a way *in*.

## 14. The state of mind as a relationship graph (owner, Dec 13)

> "this also allows for relationship graph representation of the state of mind"

The state of mind is already a graph: its nodes are things, memories, ideas and concepts, and with design 32 its edges are statements. So it can be shown the way it is:
- **A live graph view** (`<data folder>/views/mind.md`, Mermaid, under leaf `--watch`), rewritten on mind events and never on a timer:
  - it shows a voice's working set (top `mind.graph_nodes`, default 30; the Mind window's pane draws `mind.graph_pane_nodes`, 8) and the statements between those nodes;
  - edges are labelled with the relation;
  - a node is marked by status: `fact` solid, `hypothesis` dashed, `contradicted` crossed;
  - activation is shown as weight, and the other voice's shared items are tagged.
- **From the command line:** `lucytop.py --mind graph [--voice lucy|luke] [--around <node>] [--hops 2]` prints the same Mermaid, or the compact statements with `--text`.
- **Export:** `--mind export --format mermaid|cypher|graphml|json` writes the graph for other tools (a graph database, a viewer). It is read-only and masked.
- **Together with the stream** (§10): the stream shows thoughts as they happen, and the graph shows what they add up to right now.

## 15. Clarifications after the assessment (owner, Dec 13)

> "we are using the grammar and concepts we aren't converting the storage mechanisms; LLMs have come a long way to near synonyms and this is the power of the RAG and memory models; it can always fall back to English; identity should be addressed and then clauses should be used and the locative might be a good use as well; valid until should be addressed by updates and the memory decay"

- **A lens, not a storage format.** The stores stay as they are (SQLite rows, memories, mind tables, files). Statements are how a thought is *expressed* and *tested*; they're written alongside where useful, never as a replacement. Nothing is converted, and anything can stay plain English.
- **Near-synonyms are handled by meaning, not by vocabulary.** Recall (embeddings plus RAG) matches "bounced" with "restarted" at read time. Verb clustering becomes optional upkeep, not something correctness depends on. Exact chain operators still use only the core relations.
- **Identity:**
  - a statement's terms are **entity ids** wherever one exists. These are the collector's identity keys: the keys rows are already matched by (a process's argv[0] with its pid, a port with its protocol, a container name, a path, a setting key, an app's bundle id).
  - **Aliases** are `same_as` statements: from structure when certain (the container `db` `runs` postgres; port 5432 `serves` postgres), and from the model as hypotheses otherwise.
  - A term that can't be resolved stays a plain word in the narrative face. It is never forced onto an entity.
  - A chain step acts only on resolved ids.
- **Clauses.** A statement may link to another statement as a clause: `because`, `when`, `if`, `so_that`, `although`, `after`, `before`. The link has a role on each side: `nginx failed {because: port 443 is_a in_use}` and `restart nginx {after: stop apache}`. Clauses carry causes, conditions and purposes, so a recipe's steps, a hypothesis and its evidence, and a plan's reasons are all expressible.
- **The locative, used fully.** `in` covers every kind of *where*:
  - a host;
  - a path or folder;
  - a project;
  - a container or VM;
  - a network (an interface, a VPN);
  - an app;
  - a voice's perspective.
  
  It is how one statement holds in one place and not another ("the martian sky is red": true `in` that context only).
- **Validity comes from updates and decay.** There's no separate belief-revision machinery:
  - a newer reading supersedes an older one: collector facts carry the reading's time, and the latest wins;
  - soft statements fade with memory decay;
  - `valid_to` is set only when the collector sees a thing disappear, as already planned.
- **Still firm:** aggregation and arithmetic run in code (the chain quantifiers), never in the model.

## 16. A cap on uncertain beliefs (owner, Dec 14)

> "the cap size for uncertain beliefs should be a parameter that can be adjusted in configs"

- Hypotheses (statements whose status is `hypothesis`: written by the voices or the model, not yet confirmed) are capped by **settings in `config/lucytop.yaml`**, editable in Lucy Control → Settings, and listed in `config/README.md`:
  - `thought.hypotheses.max`: the total kept (default 2000);
  - `thought.hypotheses.max_per_voice`: per voice (default 1000);
  - `thought.hypotheses.min_conf`: below this confidence a hypothesis isn't kept at all (default 0.2).
- **Over the cap,** the weakest go first: lowest confidence × decayed strength (from Beta 2, confidence × accessibility; doc 51), oldest first. They are **retired** (kept in history, out of recall and the mind), never deleted, unless the owner forgets their source (erase, 23 Dec 14).
- **Exempt:** pinned items, and any hypothesis an open plan, chain or Decision refers to.
- **Checked:** on write and during dreaming. The Knowledge rows show the count against the cap.
