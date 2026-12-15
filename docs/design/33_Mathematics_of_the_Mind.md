# 33 · The mathematics of the mind

*Dec 14 2026. A paper for engineers: the formulas, parameters and theory behind LucyTop's knowledge library, memories, state of mind and grammar of thought. Its centre is a formal model (§F): the state, the operations as transitions, numbered invariants with their property tests, and the rules for extending it. Section P shows the whole process as flowcharts. It adds no decisions. Where it needs a number the sources don't give, it says **not yet set** and offers a range marked **Proposal**, for the owner to accept or change through the usual draft path.*

> **Superseded in part by 51 / 23 (Dec 14).** Doc 51 is the adopted design of the mind for Beta 2 (owner: "everything in this release"); this paper's formulas describe what is built on `main`. What 51 changes here: §3 strength and maturity are replaced by two numbers, accessibility and confidence (confidence rises only with evidence or the owner; a derived item takes the lowest confidence of its sources); §F.2 `archive(m)` (= `forget`) and I8 change: the owner's forget **erases** the item and every derived item that cites it, with content-free tombstones and Stacks history included (I8 becomes "nothing is deleted except by the owner's forget", plus "after a forget, nothing of it remains"); §5 coalesce keeps its originals recallable; §6.2 the co-occurrence window gives way to associations learned from prediction, and mentions are by meaning; §6 anticipation becomes forecasts (mechanism 13); §7.4 contradiction by recency becomes validity in time; §10 context assembly (the fixed slots) is replaced by the wake packet, with "since your last turn", and the voices grab or query the rest; §14.3 self-tuning is continuous, with no count limits, paced by evidence; §14.10 `chat.rounds` is retired (loops are caught by meaning) and inner speech never wakes a voice. New in 51 and not formalised here: surprise-gated perception, a calibrated "don't know", outcomes, habits and the getting-smarter score.

**How this relates to the other papers:** 33 is the mathematics. 31 is the overview paper, 32 the grammar of thought (formalised here in §7–§8), 45a the parameter evidence (priors, ranges, signals; §14 writes its adopted items), 45b the theory mapping (§14.11 writes its seven items as measures), and 47 the complete account of how the mind works (see 47 for the complete account). Doc 23 wins over all of them.

**Sources, and which wins.** `23_Direction_Decisions.md` (newest sections, through the Dec 14 rulings on automatic memories, the three layers, attention and focus, streams, self-tuning by the librarian, the group chat and "put it all in 2"), `26_Design_Knowledge_Library_and_State_of_Mind.md`, `26a_Research_Vector_Store_and_State_of_Mind.md`, `32_Design_Grammar_of_Thought.md` (§1–§16), `29_Plan_Stage4a_Knowledge_Baseline.md`, `35_Plan_Stage4b_Mind.md` (its Execution corrections and rulings), `37_Performance_Estimates.md` (measurements), `38_Design_Model_Routing.md` (embedding spaces and LLM tiers; accepted, with its three rulings answered on Dec 14), `41_Design_Stacks_and_Initiative.md` and `42_Plan_Stacks_and_Initiative.md` (the Stacks → memory gist), `43_Executive_Guidance.md` (the Beta 2 anchor), `44_Plan_Readable_Mind.md` (attention and focus), `45_Design_Metacognition_and_Self_Tuning.md`, `45a_Research_Mind_Parameters.md` (priors, ranges and signals) and `46_Plan_Metacognition_and_Self_Tuning.md`, `31_LucyTop_Control_Plane_Paper.md`, `config/lucytop.yaml` on `main`, and the built code under `src/lucytop/knowledge/` on `main`. Where they conflict, the newer source wins: 23 over 26 and 38, `config/lucytop.yaml` on `main` over a plan's stated default, and a plan's *Execution corrections* over its task bodies. Paper 31 has no §2.2. Its theory of mind is in §2.1 ("Theoretical core") and §4.13–§4.15, and those sections are used here.

**Revision (Dec 14, after the merge).** Stage 4a (plan 29 Tasks 1–14) is merged to `main`, and the config sweep (23 "Everything a config option") turned most of this paper's proposals into config defaults. Changes in this revision:
- every plan 29 item is now **[built]**;
- values that were **not yet set** carry their `main` config default;
- where the built form differs from the proposal, the built one is given, as with hub damping $1/\log_2(2+\deg)$ (§6.3);
- 23 "Beta scope widened" moved Stage 4b (plan 35) into the beta, and the self-modification numbers are ruled (§13.3). Stage 4b has since merged (Revision 2);
- design 38 adds embedding spaces and per-task LLM tiers (§1.3, §9.3);
- 37's measurements replace the estimates in §11;
- 23 "Local embedding gate before LLM calls" adds a novelty gate in front of background LLM calls (§4.3; built since, see Revision 2);
- 23 also rules first-run init recipes (`config/data/init/`, plan 35 T14) and a Mind window whose graph view is a Mermaid slice (§6.4). Neither adds a formula beyond the ones here.

**Revision 2 (Dec 14, after Stage 4b merged).** Plan 35 (Stage 4b, with design 38 K-a…K-f and the novelty gate) and plan 34 are on `main`, and the config sweep set nearly every value this paper had left open. Changes in this revision:
- every plan 35 and design 38 item is now **[built]**, with its `main` value: rerank weight 0.5, maturity counts 3 / 3, jumps 3 at cosine 0.70, trajectory 3, tick minimum 2 s, snapshot every 600 s, the gate 0.95 / 0.1 / 64, automatic memories 200 chars / 0.5, the self-modification trial settings and the `TUNABLES` ranges (§13.3);
- hub damping gained a second factor above `mind.degree_cap` (§6.3);
- the shared monologue became one stream per voice, the context gained an Anticipated share, and unchanged sections are sent as one line (§10);
- dreaming runs the 4b steps in its order (§9.1), and the LLM tiers are applied in config (§9.3);
- the novelty gate (§4.3) and automatic memories (§4.4) are written as built;
- new **§14** covers what 45, 45a and 46 plan for Beta 2 and Beta 3: the need curve, stability that grows with spaced use, a focus core, surprise in the gate, downscaling, the spaced gist, structure-mapped analogies, the self-assessment signals and self-tuning by the librarian.

**Status labels**, one on each item:

| Label | Meaning |
|---|---|
| **[built]** | Code and config are on `main` (plan 29 Tasks 1–14, plan 35 with design 38 K-a…K-f, plan 34, plan 20 Task 12 operators, design 32), checked by `tests/knowledge/test_invariants.py` (I1–I21). |
| **[beta 2]** | Planned for Beta 2, whose anchor is 43: plans 42 (Stacks and Initiative) and 44 (the readable mind), plan 46 Phase A with T10a (surprise in the gate), and the seven 45b items. Not built. |
| **[beta 3]** | Planned for Beta 3: plan 46 Phase B (design 45 changes #2, #3, #6, #8). Not built. |
| **[later]** | After the beta: graph and network theory for the mind (§13.2), Linux (27), plugins, the research track. |

**Reconciled naming conflicts** (newest source wins):

| Older source | Newer source (used here) |
|---|---|
| 26: task `memory_consolidate` | 29 Task 9: task **`memory_coalesce`** |
| 26 §6a.2: profile `memory` | 29 correction 14: profile **`memory_text`** (background, `needs: [notools]`) |
| 26 §4.5: `knowledge.archive_floor` | 29 Task 8: **`memory.archive_floor`** for memories. Soft chunks have no named floor (see §3). |
| 26 §8: fragmenting in 4b | 29 Task 7b additions (Dec 14): **fragmenting is in the beta** |
| 23 (early): topics `self.lucy` / `self.luke` | 23 / 26 §4.12: **`mind.monologue`** plus **`focus.lucy` / `focus.luke`** |
| 23 (early): grammar "not in the beta" | 23 (later) / 32 §10: **grammar in the beta** |
| 32 §15: `when` listed as a clause | code `grammar.py`: `when` is the **time role**. Clauses are `because, if, so_that, although, after, before`. |
| 26 §4.5: `knowledge.half_life.*` (journal 2 d, changes 1 d, memories 30 d) | config on `main`: **`knowledge.half_life_days`** {default 30, episode 7, memory 60} and `knowledge.half_life.file_summary` 30 for recall recency; **`memory.half_life_days`** 30 (explicit 180) for a memory's strength |
| 26 §4.6: `mind.recall_boost` (a score lift) | code: **`mind.recall_gain`** 0.5, an *activation* injection of the hits; there is no score lift |
| flat `memory.novel_similarity`, `join`, … and `mind.similar` | 38 §3.3, plan 35 K-c: **`memory.thresholds.<space>.*`** / **`mind.thresholds.<space>.*`**, flat keys read as fallback [built] |
| 23 (Dec 14): one shared `mind.monologue` | 23 (later, Dec 14) and `monologue.py`: **one stream per voice** (`stream.<voice>`); the voices talk on the bus. The old shared entries are migrated. |
| 23: "experience becomes a memory only through an approved proposal" | 23 (Dec 14) "Automatic memories": **small or highly unique items are kept with no Decision** (`memory.auto.*`, owner-only) |
| 33 §4.3 (first draft): gate proposals and a vote margin | config on `main`: **`tasks.gate`** {similar 0.95, min_new 0.1, window 64}; no classify vote is built |
| `mind.min_tick_seconds` (37 R6 proposal) | config: **`mind.tick_min_seconds`** 2 |
| 23 (early): "read their own stream" | 23 (Dec 14): **all three (Lucy, Luke, the librarian) hear all three streams**, each writing only its own [beta 2] |
| 23 "Embedder": Ollama *as a switch* | 23 (Dec 14, design 38 ruling 1): a second **`long` space** beside MiniLM, off by default, enabled by a Decision; memories stay in `fast` |
| 35 T2: rerank by re-embedding the hits | 35 K-b: rerank on the hits' **stored** vectors |
| 26 §4.14: self-modification prompts `memory_consolidate`, `episode_digest` | 35 ruling Q2: the built names (`memory_coalesce`, `memory_fragment`, …) |

---

## 0. Notation

| Symbol | Meaning |
|---|---|
| $x, y \in \mathbb{R}^{d}$ | embedding vectors, $d = 384$ |
| $\hat{x} = x / \lVert x \rVert$ | unit vector |
| $\cos(x,y)$ | cosine similarity |
| $t$, $\Delta t$ | wall-clock time, and the age since a reference event |
| $h$ | a half-life |
| $\tau$ | a time constant ($h = \tau \ln 2$) |
| $s$ | memory strength, in $[0,1]$ |
| $a_v(i)$ | activation of node $i$ for voice $v \in \{\text{lucy}, \text{luke}\}$ |
| $w_{ij}$ | edge weight, in $[0,1]$ |
| $\mathcal{S}$ | the soft (experience) items in the vector store |
| $\mathcal{C}$ | the memory clusters, each with a centroid $c$ |

Two decay forms appear and are the same function: $e^{-\Delta t \ln 2 / h} = 2^{-\Delta t / h} = e^{-\Delta t / \tau}$ with $\tau = h/\ln 2$. The memory side uses half-lives. The mind uses $\tau$ (`mind.tau_minutes`).

## F. The formal model

This is the centre of the paper. It describes the mind as one state, a set of operations on it, and the invariants every operation keeps. Sections 1–13 then give the maths of each part and point back here (*Formal model:* lines).

The model describes the **beta core**. §F.5 says how it grows without breaking what holds.

### F.1 State

**Base domains:**

| Symbol | Domain |
|---|---|
| $\mathbb{T} = \mathbb{R}_{\ge 0}$ | time (seconds) |
| $\mathbb{U} = [0,1]$ | the unit interval |
| $\Sigma^{+}$ | non-empty masked text: every string stored has passed `store.mask_text`, and is capped |
| $\mathcal{V} = \{\text{lucy}, \text{luke}\}$ | voices (extension point X5) |
| $\mathcal{P} = A \cup \mathcal{V} \cup \{\text{model}, \text{task}\}$ | provenance sources |
| $A = \{\text{collector}, \text{index}, \text{owner}\}$ | the **trusted sources** (`ACTORS` in code) |
| $K$ | identity keys, the collector's row identities: argv[0] with pid, port with protocol, container name, path, setting key, bundle id |
| $\mathrm{Lit} = \text{Field} \times \text{Value}$ | literals with their field context |
| $T = K \cup \mathrm{Lit} \cup \mathrm{Id}_S$ | terms. A statement id is a term too, so clauses can link statements. |
| $R$ | roles {rel, subj, obj, of, for, from, in, when, tense, not} (extension point X2) |
| $\mathrm{Rel} = \mathrm{CORE} \cup \mathrm{Open}$ | relations: the core relations, plus open verbs matching `[a-z][a-z0-9_]*` |
| $\mathrm{St}$ | statuses {fact, hypothesis, confirmed, contradicted, retired} |
| $\mathrm{Fm}$ | memory forms {episode, relation, hypothesis, snapshot, index} (X3) |
| $\mathrm{Lk}$ | memory-link kinds {part_of, about, supports, contradicts, derived_from, follows} |
| $\mathrm{Mat}$ | maturity {unverified < repeated < established} |
| $\mathrm{MS}$ | memory status {active, archived, superseded} |

**The state** is the tuple

$$
\mathcal{M} = (t,\ E,\ S,\ M,\ L,\ C,\ G,\ \alpha,\ \Pi,\ \Theta).
$$

The components:

1. **Clock.** $t \in \mathbb{T}$, the current time. Every decayed quantity is a function of $t$ and is never stored (§F.2, `decay`).

2. **Entities.** $E \subseteq K$, the perceptions. Each $e \in E$ carries a kind and last-seen time $\ell(e) \in \mathbb{T}$, and a validity interval $[\mathrm{vf}(e), \mathrm{vt}(e))$ with $\mathrm{vt}(e) \in \mathbb{T} \cup \{\infty\}$.

3. **Statements.** $S$ is a finite set of records

$$
\sigma = (\mathrm{id},\ \mathrm{text} \in \Sigma^{+},\ \varphi : R \rightharpoonup T,\ \mathrm{cl} : \mathrm{CLAUSES} \rightharpoonup \mathrm{Id}_S,\ \mathrm{st} \in \mathrm{St},\ \mathrm{conf} \in \mathbb{U},\ \mathrm{src} \in \mathcal{P},\ \mathrm{voice} \in \mathcal{V} \cup \{\bot\},\ \mathrm{vf},\ \mathrm{vt},\ \mathrm{at}).
$$

   - $\varphi(\text{rel}) \in \mathrm{Rel}$ when defined.
   - $\mathrm{formal}(\sigma) \iff \text{rel} \in \operatorname{dom}\varphi$.
   - The **hypotheses** are $H = \{\sigma \in S : \mathrm{st}(\sigma) = \text{hypothesis}\}$, and $H_v = \{\sigma \in H : \mathrm{voice}(\sigma) = v\}$.

4. **Memories.** $M$ is a finite set of records

$$
m = (\mathrm{id},\ \mathrm{text} \in \Sigma^{+},\ \mathrm{form} \in \mathrm{Fm},\ \mathrm{hard},\ \mathrm{pinned},\ \mathrm{explicit} \in \mathbb{B},\ s_0 \in \mathbb{U},\ t_0 \in \mathbb{T},\ h \in \mathbb{R}_{>0} \cup \{\infty\},\ u, n^{+}, n^{-} \in \mathbb{N},\ \mathrm{mat} \in \mathrm{Mat},\ \mathrm{ms} \in \mathrm{MS},\ \mathrm{sup} \in \mathrm{Id}_M \cup \{\bot\},\ \mathrm{srcs},\ \mathrm{hist},\ \Phi_m \subseteq \mathrm{Id}_S).
$$

   Here $u, n^{+}, n^{-}$ are the counters uses, successes and failures, $\mathrm{sup}$ is `supersedes`, $\mathrm{hist}$ is the history (a list of earlier texts), and $\Phi_m$ is the memory's formal face. Each memory also has a vector $\hat{x}_m \in S^{383} \subset \mathbb{R}^{384}$, a cached function of its text (§1).

5. **Memory links.** $L \subseteq \mathrm{Id}_M \times \mathrm{Id}_M \times \mathrm{Lk} \times \mathbb{U}$. These are also statements (design 32 §4), so $L$ is a view of $S$ restricted to link relations.

6. **Clusters.** $C$ is a finite set of $(c, \mu, n, \mathrm{members})$, with centroid $c \in S^{383}$, running mean $\mu$, count $n \in \mathbb{N}_{>0}$, and $\mathrm{members} \subseteq \mathrm{Id}_M$. The member sets partition the active soft memories.

7. **Mind graph.** $G = (V, E_G, w)$:
   - $V \subseteq E \cup \mathrm{Id}_M \cup \mathrm{Ep} \cup \mathrm{Cn} \cup \mathrm{Id}$, the entity, memory, episode, concept and idea nodes;
   - $E_G \subseteq \mathrm{Id}_S$, the statements whose subj and obj are both in $V$;
   - $w : E_G \to \mathbb{U}$, the weight, stored with its stamp and decayed lazily.

8. **Activation.** $\alpha : \mathcal{V} \times V \rightharpoonup \mathbb{U} \times \mathbb{T}$, storing a value and its stamp. The current value is $a_v(i, t) = a\, e^{-(t-t_i)/\tau}$ (§6).

9. **Monologues.** $\Pi = (\Pi_{\text{shared}},\ \Pi_{\text{focus}})$:
   - $\Pi_{\text{shared}}$ is a sequence of $(t, v, \mathrm{text}, \mathrm{pointers})$;
   - $\Pi_{\text{focus}} : \mathcal{V} \times \mathrm{Task} \to$ sequences, with each task open or closed.

10. **Parameters.** $\Theta \in \prod_{k \in \mathrm{Keys}} D_k$, the configuration. Each key's domain $D_k$ is its `config/schema.yaml` entry (type, min, max; plan 29 correction 7). $\Theta$ changes only by an owner's apply (drafts only), or in 4b by guarded self-modification within code-fixed ranges.

**Derived notions** used below:

- **Id universe.** $\mathrm{ids}(\mathcal{M}) = \mathrm{Id}_M(M) \cup \mathrm{Id}_S(S)$.
- **Resolution.** $\operatorname{res}(m)$ follows $\mathrm{sup}$ to its end: $\operatorname{res}(m) = m$ if $\mathrm{sup}(m) = \bot$, else $\operatorname{res}(\mathrm{sup}(m))$.
- **Decayed strength.** $s_m(t) = s_0\, 2^{-(t - t_0)/h}$, with $s_m(t) = s_0$ when $h = \infty$.
- **Trust.** $\operatorname{may\_act}(\sigma) \iff \mathrm{formal}(\sigma) \wedge \mathrm{st}(\sigma) \in \{\text{fact}, \text{confirmed}\} \wedge \mathrm{src}(\sigma) \in A$.

### F.2 Operations

Every operation is a partial function $o : \mathcal{M} \times \mathrm{Args} \rightharpoonup \mathcal{M}$, or $\mathcal{M} \times \mathrm{Args} \to \mathrm{Out}$ for a **query**. Conventions:
- **Frame rule:** anything a postcondition doesn't mention is unchanged.
- **Refusal:** when a precondition fails, the operation is refused, $o(\mathcal{M}) = \mathcal{M}$ plus a reason. It is never a partial write.
- **Atomicity:** every operation is one transaction (`test_half_done_coalesce_rolls_back` generalises to all of them).

**Perception and narration:**

| Operation | Pre | Post | Status |
|---|---|---|---|
| `perceive(rows, job)` | rows come from the collector | $E' = E \cup \mathrm{keys}(\text{rows})$, with $\ell$ updated. Each row's statements are added with $\mathrm{st} = \text{fact}$, $\mathrm{src} = \text{collector}$. An entity $e$ absent from a complete reading gets $\mathrm{vt}(e) = t$, and so do its structural statements. | [built] T10 |
| `narrate(records, mapping)` (query) | none | returns statements with $\mathrm{text} \ne \varepsilon$. An unmapped record gives one plain sentence; literals keep their field. | [built] |
| `ingest(event)` | none | adds episode and memory nodes and `mentions` statements. `co_occurs`: $w' = w + \eta(1-w)$. `similar`: top 5 with $\cos \ge$ `mind.similar`. | [built] T10 |

**Memories:**

| Operation | Pre | Post | Status |
|---|---|---|---|
| `remember(text, form, pinned, src)` | text is non-empty after masking | a new active $m$ with $u = n^{\pm} = 0$, mat = unverified, $h$ = `memory.half_life_days` 30 d (explicit: `explicit_half_life_days` 180 d; $\infty$ if pinned), and $s_0$ = `memory.initial_strength` 1.0. Journaled. | [built] T8 |
| `candidate(x)` | $x$ soft | if $\operatorname{novel}(x)$ (§4): the **auto gate** first (owner ruling, Dec 14: "make small memories or highly unique memories automatic"). With $g$ open (`memory.auto.enabled`, not paused by F12, under `memory.auto.per_day` when that is non-zero (0, the default, is unlimited), the knowledge guard not refusing the text): **small**, $\lvert x \rvert \le$ `memory.auto.max_chars` 200, gives `auto_write`$(x)$ with no model call and no vector needed; **unique**, $\max(\max_{m} \cos(x,m), \max_{y \ne x\ \text{soft}} \cos(x,y)) \le$ `memory.auto.max_similar` 0.5 in the fast space, gives `auto_write` of the text `memory_propose` writes (one per item). No engine (no librarian or embedder): never unique (fail closed). Otherwise queue `memory_propose`, whose result is a proposed `memory` action, a `remember` only after the owner approves it. Not novel: `reinforce`$(\arg\max_m \cos(x,m))$. Hard $x$: refused. | [built] T8; auto gate (23, Dec 14) |
| `auto_write(x, why)` | text non-empty after masking; $g$ open | a new active $m$ as `remember` with explicit = false ($h$ = `half_life_days`), pinned = false, $\mathrm{srcs} = \{\text{auto}\} \cup$ provenance, hist = [auto, why], its statements only hypotheses from `auto` (never `may_act`). Journaled and narrated ("remembered: …", narratives `memory.auto`). Undone by the owner's `archive` (Control → Knowledge, `F`), kept by `pin` (`p`). Growth is handled by decay and `archive`, never deletion. | [built] [built] |
| `recall(q, …)` (**query**) | none | returns hits ranked by `final` (§2). Pure: $\mathcal{M}$ is unchanged. | [built] T7 |
| `touch(hits)` | the hits came from a recall | batched `last_access` bump on chunks; and `inject` when `agent` is given | [built] T7 |
| `reinforce(m, src)` | $m$ active, soft | $u' = u + 1$, $\mathrm{srcs}' = \mathrm{srcs} \cup \{src\}$, $s_0' = s_m(t) + \alpha_r(1 - s_m(t))$ ($\alpha_r$ = `memory.reinforce` 0.2, `reinforce_form` saturating, §3), $t_0' = t$. Maturity promotion (`promote`) runs inside `reinforce` and `succeed` (plan 35 T1). | [built] T8, 35 T1 |
| `decay(Δ)` | $\Delta \ge 0$ | $t' = t + \Delta$. Nothing else is stored: $s$, $a$ and $w$ are lazy functions of $t$. | [built] |
| `coalesce(X)` | $X \subseteq$ one cluster, $\lvert X \rvert \ge$ `merge_min`, pairwise $\cos \ge$ `merge_similarity`, all soft and active | a new $m^{*}$: counters summed, srcs and links unioned, mat max, $s_0(m^{*}) = \max_{x \in X} s_x(t)$ and $t_0 = t$ (§F is otherwise silent on strength: the maximum, so consolidation never weakens the strongest member), hist holds the originals. Each unpinned $x \in X$ gets ms = superseded and sup = $m^{*}$; pinned members stay active. Links and mind edges are contracted by $\pi$ (§5.3). The operation checks its own precondition and refuses (writes nothing) when it fails: count, status, softness and one cluster always; the pairwise similarity wherever the vectors are at hand (dreaming and the librarian hold the engine; an owner's approval in another process re-checks the rest). | [built] T9 |
| `fragment(m)` | $\operatorname{split}(m)$ (§5.2), not pinned, active, soft | parts $q_1..q_r$ and an index $\iota$ with $q_a \xrightarrow{\text{part\_of}} \iota$; $m$ gets ms = superseded, sup = $\iota$; incoming links are re-pointed to $\iota$ | [built] 7b |
| `archive(m)` (= `forget`) | $m$ active. Pinned: only the owner's explicit forget ($\mathrm{src}$ = owner); a voice's or a task's forget of a pinned $m$ is refused. Upkeep (dreaming's archive pass) never archives a pinned or hard $m$ | ms = archived, journaled as the owner's action when the owner forgot it. The row and its history are kept. | [built] T8, T9 |
| `pin(m)` | $m$ exists | pinned = true, $h = \infty$, $s_0 = s_m(t)$ (frozen at its current value) | [built] T8 |

**Attention:**

| Operation | Pre | Post | Status |
|---|---|---|---|
| `inject(v, N, g)` | $g \in \mathbb{U}$ | for $i \in N$: $a' = a_v(i,t) + g(1 - a_v(i,t))$, stamp $t$ (`mind.inject_form` saturating, §6.3) | [built] T10 |
| `tick(v)` | none | spreading by the §6.3 rule: ≤ 2 hops, ≤ 20 out-edges per node, stoplist skipped, values clipped to $\mathbb{U}$ | [built] T10 |
| `share(v → u, N, reason)` | $N \subseteq V$ | `inject(u, N, share_gain)`, tagged $v$. $S$, $M$ and $\Theta$ are unchanged. | [built] T10 |
| `note(v, text, task?)` | none | appends to $\Pi_{\text{shared}}$, or to $\Pi_{\text{focus}}(v, task)$. Then `ingest`. | [built] T11 |

**Belief:**

| Operation | Pre | Post | Status |
|---|---|---|---|
| `hypothesise(σ, v)` | $\mathrm{src} \in \mathcal{V} \cup \{\text{model}, \text{task}\}$, $\mathrm{conf} \ge$ `min_conf` | $\sigma$ added with st = hypothesis, voice $v$; then `retire_cap` | [built] 7b |
| `assert_fact(σ)` | $\mathrm{src}(\sigma) \in A$ | $\sigma$ added with st = fact; then `contradict` for any conflict (§7.4) | [built] |
| `confirm(h, e)` | $h \in H$, `may_act(e)`, same key $\kappa$ | st(h) = confirmed, src(h) = src(e) | [built] |
| `contradict(σ_old, σ_new)` | both facts, conflicting, $\mathrm{at}(\sigma_{\text{new}}) > \mathrm{at}(\sigma_{\text{old}})$ | $\mathrm{vt}(\sigma_{\text{old}}) = \mathrm{at}(\sigma_{\text{new}})$, st = contradicted; $\sigma_{\text{old}}$ is kept | [built] T10 |
| `retire_cap()` | none | while a cap is exceeded (§8), the non-exempt $h$ with the smallest $\rho(h) = \mathrm{conf}\cdot s_h(t)$ (oldest first) gets st = retired | [built] 7b |

**Action:**

| Operation | Pre | Post | Status |
|---|---|---|---|
| `may_act(σ)` | — | a predicate (§F.1) | [built] |
| `act(step, Γ)` | Γ, the step's guard statements, is non-empty, and `may_act` holds for every $\sigma \in \Gamma$. An `about` guard is never the only guard on a heavy step. | outside the mind: a chain step or Decision runs. Inside the mind, only its outcome is recorded (a `perceive` of the result, a journal row). The mind never acts by itself. | [built] plan 20 T12 |

### F.3 Invariants

Each invariant holds in the initial state (empty sets, $\Theta$ the defaults) and is preserved by every operation in §F.2, so it holds in every reachable state.

| # | Invariant | Formal statement |
|---|---|---|
| **I1** | Narratives always exist | $\forall \sigma \in S:\ \mathrm{text}(\sigma) \in \Sigma^{+}$, and $\forall m \in M:\ \mathrm{text}(m) \in \Sigma^{+}$. Plain language is always a valid statement. |
| **I2** | Only trusted facts act | $\mathrm{act}(step, \Gamma)$ happened $\Rightarrow \forall \sigma \in \Gamma:\ \operatorname{may\_act}(\sigma)$ |
| **I3** | Facts come from trusted sources | $\mathrm{st}(\sigma) = \text{fact} \Rightarrow \mathrm{src}(\sigma) \in A$ |
| **I4** | Confirmation is independent of the voices | $\mathrm{st}(\sigma) = \text{confirmed} \Rightarrow \mathrm{src}(\sigma) \in A$, and the confirming evidence $e$ has $\mathrm{src}(e) \notin \mathcal{V} \cup \{\text{model}, \text{task}\}$ |
| **I5** | Sharing moves attention, not truth | `share` and `note` leave $S$'s statuses, confidences and sources unchanged |
| **I6** | No dangling references | every endpoint of $L$, every memory node in $V$, and every $\Phi_m$ id resolves: $\operatorname{res}(x)$ is defined and active, or $x$ itself is archived and kept |
| **I7** | Supersession is a forest | the graph $\{(m, \mathrm{sup}(m))\}$ is acyclic; $\mathrm{sup}(m) \ne \bot \Leftrightarrow \mathrm{ms}(m) = \text{superseded}$ |
| **I8** | Nothing is deleted (from Beta 2: except by the owner's forget, which erases; 23 Dec 14) | $\mathrm{ids}(\mathcal{M}) \subseteq \mathrm{ids}(o(\mathcal{M}))$ for every operation. Archive, supersede, retire and contradict only change status. |
| **I9** | Hard and pinned memories don't decay | $\mathrm{hard}(m) \vee \mathrm{pinned}(m) \Rightarrow h(m) = \infty$; such $m$ are never candidates, and never archived or superseded by upkeep |
| **I10** | Decay is monotone between events | with no write to $m$, $i$ or $e$: $s_m$, $a_v(i, \cdot)$ and $w(e)$ are non-increasing in $t$ |
| **I11** | Bounded quantities | $s, a, w, \mathrm{conf} \in [0,1]$ everywhere |
| **I12** | Spreading terminates and is bounded | one `tick` updates at most $\lvert \mathrm{seeds} \rvert \cdot (20 + 20^2)$ activations and terminates in ≤ 2 hops |
| **I13** | Caps hold | after every write, $\lvert H \setminus \mathrm{Ex} \rvert \le$ `max` and $\lvert H_v \setminus \mathrm{Ex} \rvert \le$ `max_per_voice`, where Ex is the exempt set; and $\forall h \in H:\ \mathrm{conf}(h) \ge$ `min_conf`. The working set has at most `working_set` nodes per voice, and the context at most `context_bytes`. |
| **I14** | Validity intervals are consistent | $\mathrm{vf} \le \mathrm{vt}$; $\mathrm{st} = \text{contradicted} \Rightarrow \mathrm{vt} < \infty$; for a declared-functional key, at most one non-contradicted fact has $\mathrm{vt} = \infty$ |
| **I15** | Coalesce conserves counters | for `coalesce(X)`: $u(m^*) = \sum_X u$, and the same for $n^{\pm}$; $\mathrm{mat}(m^*) = \max_X \mathrm{mat}$ |
| **I16** | Maturity is monotone | for each id, mat never decreases |
| **I17** | Recall is a query | $\mathrm{recall}$ leaves $\mathcal{M}$ unchanged; only `touch` writes, and only `last_access` and activation |
| **I18** | Everything is masked | no stored string matches a `SECRET_RULES` / `SENSITIVE` pattern |
| **I19** | Clusters partition active soft memories | the member sets are disjoint and cover exactly $\{m : \mathrm{ms} = \text{active},\ \neg\mathrm{hard}\}$; every $c$ is a unit vector |
| **I20** | Parameters stay in their domains | $\Theta \in \prod_k D_k$; a refused edit leaves $\Theta$ unchanged |
| **I21** | Self-applied changes are versioned and revertible | every self-applied $\Theta$ or prompt change is a `selfmod:<name>` version, and `revert` restores the exact prior value (§13.3; `test_inv_21_*`). Beta 2 extends it to self-applied tunables (46 T3). |
| **I22** [beta 2] | No voice text acts as an instruction | no voice-authored text reaches a turn unfenced, and no non-owner write lands in Stacks `instructions/` (plan 42 T11; on feature/p42, not on `main`). |
| **I-auto** | Experience memories need approval unless the auto gate admits them | a memory written from an experience item exists only after the owner approved its `memory` action, **unless the auto gate admitted the item (small or unique), and then it is soft, unpinned, never `may_act`**: $\mathrm{auto}(m) \Rightarrow \neg\mathrm{hard}(m) \wedge \neg\mathrm{explicit}(m) \wedge \mathrm{srcs}(m)_0 = \text{auto}$, born with pinned = false (only the owner pins it later), and $\forall \sigma \in \Phi_m:\ \neg\operatorname{may\_act}(\sigma)$. `memory.auto.*` is outside selfmod's scope (`PROTECTED_KEYS`). Checked by `check_auto` (`test_inv_auto_experience_needs_approval_unless_auto_gate` and the state machine). |

### F.4 Checking the invariants

One Hypothesis `RuleBasedStateMachine`, `tests/knowledge/test_invariants.py`, drives the code:
- **Rules:** one per operation in §F.2, with arguments drawn from small alphabets (a handful of ids, short texts, a few keys).
- **Fixtures:** `FakeEmbedder` and a fake clock (`decay` is a rule that advances it).
- **Invariants:** each one is an `@invariant()` method, so it is checked after every step of every random sequence.
- **Per-invariant tests:** each also gets its own focused `@given` test, named as below, so plan 29 can adopt the list directly.

The `hypothesis` package isn't a dependency today. Adding it to the test extra is a dev-only dependency change, and the owner's call.

| Invariant | Test | What the property generates |
|---|---|---|
| I1 | `test_inv_1_narrative_always_present` | random records and mappings, including unmapped and unparseable ones, through `narrate` and `parse`; random `remember` |
| I2 | `test_inv_2_only_trusted_facts_act` | random guard sets mixing statuses and sources; `act` must refuse unless all satisfy `may_act` |
| I3 | `test_inv_3_facts_only_from_trusted_sources` | random writes from every source in $\mathcal{P}$ |
| I4 | `test_inv_4_confirmation_needs_independent_evidence` | sequences of voices agreeing (any number of times), interleaved with trusted evidence |
| I5 | `test_inv_5_share_moves_attention_not_truth` | random `share` and `note` between voices |
| I6 | `test_inv_6_no_dangling_references` | random link graphs, then random interleavings of `coalesce`, `fragment`, `archive` |
| I7 | `test_inv_7_supersedes_is_a_forest` | the same sequences as I6 |
| I8 | `test_inv_8_archive_never_deletes` | any sequence; compare the id sets before and after each step |
| I9 | `test_inv_9_hard_and_pinned_never_decay` | `pin`, hard items, `decay`, then upkeep |
| I10 | `test_inv_10_decay_monotone_without_events` | random times with no writes between |
| I11 | `test_inv_11_bounded_in_unit_interval` | many `inject`, `reinforce`, Hebbian updates and `tick`s |
| I12 | `test_inv_12_spread_terminates_and_is_bounded` | random graphs with hubs and cycles; count updates per tick |
| I13 | `test_inv_13_caps_hold` | floods of `hypothesise` across voices with small caps in $\Theta$; exempt items mixed in |
| I14 | `test_inv_14_validity_intervals_consistent` | out-of-order `assert_fact` with the same key |
| I15 | `test_inv_15_coalesce_conserves_counters` | random clusters with random counters |
| I16 | `test_inv_16_maturity_monotone` | random `reinforce`, successes, `coalesce` |
| I17 | `test_inv_17_recall_is_a_query` | random queries; the store snapshot is unchanged, except `last_access` after `touch` |
| I18 | `test_inv_18_everything_masked` | texts with planted secrets in every write path |
| I19 | `test_inv_19_clusters_partition_active_soft` | random memory streams, archives, coalesces, then a recluster |
| I20 | `test_inv_20_parameters_within_schema` | random out-of-range edits through `lucy_settings` |

### F.5 Room to grow

**Extension points:**

| # | What can be added | Where |
|---|---|---|
| X1 | relations: open verbs (free); new **core** relations | open verbs anywhere; core = a code change to `CORE` |
| X2 | roles and cases (for example a comitative "with", or an instrumental split from `from`) | $R$ |
| X3 | memory forms and link kinds | $\mathrm{Fm}$, $\mathrm{Lk}$ |
| X4 | node kinds and edge sources in $G$ | $V$, $E_G$ |
| X5 | voices: a third voice, tasks as voices | $\mathcal{V}$ |
| X6 | provenance sources: a plugin, an external database through a tool | $\mathcal{P}$ |
| X7 | operations: new transitions or queries | §F.2 |
| X8 | embedders and engines (model, dim) | §1 interfaces |
| X9 | parameters | $\Theta$ keys |

**Conservative-extension rule.** An extended model $\mathcal{M}^{+}$ with operations $O^{+} \supseteq O$ is **conservative** when all six hold:

1. **Invariant preservation.** For every new operation $o$ and every invariant $I_k$: $I_k(\mathcal{M}) \Rightarrow I_k(o(\mathcal{M}))$. Each new $o$ ships with its rule in the state machine of §F.4, and I1–I21 must pass unchanged.
2. **Reduct.** Projecting any reachable $\mathcal{M}^{+}$ onto the core signature gives a state the core could have reached. Equivalently, new operations write core components only *through* core operations (`remember`, `hypothesise`, `inject`, `assert_fact`, …), never by direct mutation.
3. **Default to the weakest status.** New kinds, forms, relations and sources start untrusted: soft, decaying, `hypothesis`. Anything a model or research operator produces enters as a hypothesis or a pure query result, never as a fact.
4. **The trusted set is closed in code.** $A$ grows only by a code change and the owner's approval, the same as `ALLOWED` and the never-read list ("security in code"). X6 sources join $\mathcal{P} \setminus A$ by default.
5. **Bounded.** A new operation that walks the graph or calls a model declares its bound (hops, fan-out, a budget in $\Theta$), so that I12 and I13 extend to it.
6. **New core relations are definitional.** A relation added to `CORE` comes with its closure behaviour (transitive or not, hop limit, functional or not), declared once in code.

**Core and later:**

| Layer | Contents | Status |
|---|---|---|
| Beta core | everything in §F.1–§F.4 | [built] |
| 4b | operations below; each is a conservative extension (plan 35, merged) | [built] |
| Beta 2 / Beta 3 | the operations in §14: attention, need-curve logging, self-tuning by the librarian, stability, focus core, surprise, downscaling | [beta 2] / [beta 3] |
| post-beta | graph-theory operators (§13.2): community detection, PPR, link prediction, motif mining, taxonomy induction, MDL coalescing | [later] |

The 4b operations (plan 35, all **[built]**, each with its invariant test in `test_invariants.py`), and what each must respect:

| Operation | Plan 35 | Must respect |
|---|---|---|
| `succeed(m, ok)` and `promote(m)`: maturity unverified → repeated → established, never demoted | T1 | I16 |
| `recall(…, rerank)`: reorder the top `knowledge.rerank.top` by stored-vector cosine | T2, K-b | I17 (still a query) |
| `switch_embedder(model)`: new vectors built beside the old, swapped when complete; a `model` Decision | T3 | I19 |
| `anticipate(v)`: prefetch into a tier of `mind.anticipate` items | T4 | I12, I13 (tier cap) |
| `jump(v)`: spread over on-the-fly kNN; a used jump becomes `similar` through `ingest` | T4 | I11, I12 |
| `snapshot(v, reason)`: a memory of form snapshot on a `NOTABLE` event | T5 | rule 2 (via `remember`), I8 |
| `norms()`: hard-by-source docs from history; `fold` archives covered change chunks | T6 | I3 (source = collector history) |
| `bridge(v)`, `reflect()`, `label()`: ideas and concepts citing existing ids | T7 | rule 3 (hypotheses only), I6 (an unknown id rejects the whole result), budget |
| `test_hypothesis(h)`: a read-only check; only its trusted result can `confirm`; a trusted conflict makes it `contradicted` with `valid_to` | T8 | I4, I14 |
| `selfmod(k, θ)`, `revert`, `checkpoint`, `restore`, `freeze`: a step in $\Theta$ within its code range, at most `selfmod.max_step` | T9 | I20, plus a new invariant **I21**: every self-applied $\Theta$ change is versioned and revertible (`test_inv_21_selfmod_versioned_and_revertible`) |
| `trial`, `watch`: promote only on held-out probes; roll back on drift | T10 | I21 |
| `route(kind) → space` and recall across spaces (design 38) | K-d, K-e | I11 and I19 **per space**: cosines are never compared across spaces |
| `gate(t, x)`: skip a background call whose input is not new (§4.3) | correction 10 | removes calls only; never changes a result |
| `auto_write(x)`: keep a small or unique item with no Decision (§4.4) | 23, Dec 14 | rule 3 (its statements are hypotheses), I8, I18 |

The post-beta operators must be pure queries over $\mathcal{M}$, or emit hypotheses, never facts (rule 3).

---

## P. The whole process as flowcharts

This section shows how everything in this paper fits together: which components exist, what goes in and out of each, what each one does, what states things move through, and how they connect. The diagrams are Mermaid. The numbers on them come from the sections that follow, and each diagram names the section with the maths.

### P.1 Components and connections

**Who runs where, what they own, and how they talk.** Solid arrows are writes or calls. Dotted arrows are reads.

```mermaid
flowchart TB
  subgraph Inputs["Inputs from the machine and the owner"]
    COLL["Collector<br/>(one per host)"]
    JOUR["Journal and episodes"]
    OWN["Owner<br/>(Lazy, F4, Control)"]
    FILES["Files, manuals, apps, settings"]
  end

  subgraph Lib["Librarian process (scope librarian, supervised by the collector)"]
    GUARD["Guard<br/>never-read list, masking"]
    INDEX["Indexers<br/>manuals, apps, settings,<br/>filemap, usage, lucytop docs"]
    EMB["Embedder<br/>MiniLM 384-d"]
    ENG["Vector engine<br/>numpy, exact cosine"]
    RECALL["recall()<br/>vector + FTS5, RRF, boosts"]
    MEMP["Memory proposer<br/>novelty, reinforce"]
    DREAM["Dreamer<br/>idle-time step queue"]
    MIND["Mind loop<br/>ingest, inject, tick"]
  end

  subgraph Stores["Stores (all WAL, 0600, in the data folder)"]
    KDB[("knowledge.sqlite3<br/>docs, chunks, vectors, FTS5, file map<br/>rebuildable")]
    SDB[("state.sqlite3<br/>memories, links, asks, journal<br/>precious")]
    MDB[("mind.sqlite3<br/>nodes, statement edges, activation<br/>capped")]
  end

  subgraph Out["Readers and voices"]
    HOOK["Claude Code hooks<br/>UserPromptSubmit, SessionStart"]
    LUCY["Lucy (F4)"]
    LUKE["Luke (CC slot)"]
    LAZY["Lazy Terminal"]
    TASKS["Task runner<br/>(model calls via gateway)"]
    CHAINS["Chains and Decisions<br/>(the only way to act)"]
  end

  FILES --> GUARD --> INDEX --> EMB --> ENG
  INDEX --> KDB
  ENG --> KDB
  COLL -- "rows, changes, events (bus)" --> MIND
  COLL -- "rows" --> MEMP
  JOUR -- "episodes, turns" --> MEMP
  JOUR --> MIND
  OWN -- "remember, pin, forget" --> SDB
  MEMP -- "novel: memory_propose" --> TASKS
  TASKS -- "new memory text" --> SDB
  MEMP -- "reinforce" --> SDB
  SDB -. "embed new/changed" .-> EMB
  DREAM -- "coalesce, fragment, archive" --> SDB
  DREAM -- "model steps" --> TASKS
  MIND --> MDB
  RECALL -. reads .-> KDB
  RECALL -- "inject hits" --> MIND
  HOOK -- "recall.sock (≤ hook_wait)" --> MIND
  HOOK --> LUCY
  HOOK --> LUKE
  LUCY -- "MCP: recall, mind, remember,<br/>pin, forget, note, facts" --> RECALL
  LUKE -- "same tools" --> RECALL
  LUCY <-- "bus: mind.share, handoffs (own streams stream.lucy / stream.luke)" --> LUKE
  LAZY -- "recall top 5" --> RECALL
  LUCY --> CHAINS
  LUKE --> CHAINS
  CHAINS -. "may_act: fact or confirmed,<br/>from collector, index, owner" .-> MDB
```

**Each component at a glance:**

| Component | Inputs | Outputs | Actions | States it keeps | Connects to | Status |
|---|---|---|---|---|---|---|
| **Guard** | file paths, tool calls | allowed or refused (with reason), masked text | resolves symlinks, refuses never-read paths, runs only fixed tools | none | indexers | [built] |
| **Indexers** | manuals, apps, settings, file map, usage signals, LucyTop docs | hard docs and chunks, file rows, usage scores, certain statements | discover, read, chunk, version by source | per-source version | guard, embedder, `knowledge.sqlite3` | [built] |
| **Embedder** | texts (≤ 256 tokens) | unit 384-d vectors | mean-pool and normalise (§1) | loaded or unloaded (600 s idle); keyword-only with a reason | indexers, proposer, recall | [built] |
| **Vector engine** | ids, vectors, masks | top-$k$ (id, cosine) | add, remove, search, save, load | the matrix plus a `knowledge-vectors.npz` snapshot | embedder, recall | [built] |
| **recall()** | query, kinds, $k$, since, agent | ranked hits with `why` | embed, search both lists, RRF, boosts (§2) | none (a query; `touch` writes) | engine, FTS5, mind, all readers | [built] |
| **Memory proposer** | soft experience items | new memories (via a task) or a reinforcement; asks | novelty test (§4), reinforce (§3), queue asks | clusters and centroids | embedder, `state.sqlite3`, tasks | [built] |
| **Dreamer** | the idle signal, the step queue | coalesced, fragmented and archived memories; fresh centroids | idle-time steps (§9) | awake, dreaming, waiting | `state.sqlite3`, tasks, bus | [built] |
| **Mind loop** | collector rows, journal, turns, recall hits, shares | the working set per voice; statement edges | perceive, ingest, inject, tick, share (§6) | the graph and per-voice activation | bus, `mind.sqlite3`, hooks | [built] |
| **Grammar** | lines, records, patterns | statements, sentences, matches, `may_act` | parse, render, narrate, match, confirm (§7) | none (pure) | everything that reads or writes statements | [built] |
| **Hooks** | a voice's prompt | fenced context ≤ 6 KiB | assemble the sections (§10) | none | librarian socket, Lucy, Luke | [built] |
| **Tasks** | queued requests | memory text, summaries, coalesced or fragmented text | budgeted model calls through the gateway | per-day budget counters | proposer, dreamer | [built] |
| **Chains and Decisions** | guard statements | actions on the machine | act only when `may_act` holds for every guard | open, approved, done | voices, the owner | [built] |
| **Reflection and labels** (`reflect.py`) | working-set changes, memory clusters | `idea` and `concept` nodes as hypotheses, citing existing ids | bridges (no model), `mind_reflect`, `mind_label` tasks | budgets per day | mind, tasks | [built] plan 35 T7 |
| **Hypothesis tester** (`hypotest.py`) | open hypotheses | confirmed or contradicted statements; Decisions for checks that would act | read-only checks on facts and changes | none | facts, collector changes, Decisions | [built] T8 |
| **Norms** (`norms.py`) | metrics, history, changes | per-job baselines as hard docs and collector facts | rolling mean, p10, p90, change rate | one version per window | store, library | [built] T6 |
| **Self-modification** (`selfmod.py`, `trial.py`) | measures, held-out probes | one in-scope prompt or tunable changed, versioned | trial, promote, watch, revert, checkpoint, freeze | versions, checkpoints, the trial in progress | Settings, tasks, Control | [built] T9–T10 |
| **Spaces** (`spaces.py`) | a chunk's kind | its embedding space (`fast`, `long`) | route; recall per space, fused by rank | one engine per space | embedder, engine, recall | [built] design 38 K-d; `long` off until a Decision |
| **Novelty gate** (`plane/tasks.py` `_gate`) | a gated task's input | the call, or `skipped: not novel` | embed (fast), compare with the task's ring or subject ring | rings in store meta `gate:<task>` | task runner, librarian `similar` | [built] (§4.3) |
| **Auto gate** (`memory.py` `auto_verdict`) | a novel experience item | an automatic memory, or the Decision path | small or unique test (§4.4) | none | proposer, Control → Knowledge | [built] |
| **Init recipes** (`init.py`, `config/data/init/`) | first start, `--init` | the machine baseline in the library | chains and tasks, resumable, idle-paced | store meta `init.done` | indexers, collector | [built] plan 35 T14 |

### P.2 The main loop: from perception to action

**What happens to one piece of experience,** end to end.

```mermaid
flowchart LR
  A["Something happens<br/>(collector row, owner command,<br/>voice turn, Lazy answer)"] --> B["Mask and narrate<br/>→ statement + sentence"]
  B --> C["Embed<br/>→ 384-d unit vector"]
  C --> D{"Novel?<br/>fewer than 3 neighbours ≥ 0.75<br/>and below 0.72 to every centroid"}
  D -- yes --> E["Task memory_propose<br/>→ new memory, unverified"]
  D -- no --> F["Reinforce nearest memory<br/>uses+1, strength up"]
  B --> G["Mind ingest<br/>entity nodes, co_occurs (Hebbian),<br/>mentions, similar"]
  E --> G
  F --> G
  G --> H["Inject + tick<br/>spread 2 hops, top 20, decay τ"]
  H --> I["Working set per voice<br/>top 40 by activation"]
  I --> J["Per-turn context<br/>working memory, anticipated,<br/>focus, own stream, pending"]
  J --> K["Lucy or Luke thinks<br/>(notes, hypotheses, plans)"]
  K -- "note" --> G
  K -- "hypothesis" --> L{"may_act?"}
  L -- "no: needs a trusted source" --> M["Kept as a hypothesis<br/>(capped, retired when weakest)"]
  L -- "yes: fact or confirmed" --> N["Chain step or Decision acts"]
  N --> A
```

### P.3 recall(): a query from question to ranked hits (§2)

```mermaid
flowchart TB
  Q["Query text<br/>+ kinds, k, since, agent"] --> S{"Librarian answers<br/>within 0.3 s?"}
  S -- no --> FB["FTS5 only<br/>why = keywords<br/>notice: librarian isn't running"]
  S -- yes --> E["Embed query (3–8 ms)"]
  E --> V["Vector top 50<br/>masked: kinds, since, not archived"]
  Q --> K["FTS5 bm25 top 50<br/>≤ 8 terms, stop words dropped"]
  V --> R["RRF: Σ 1 / (60 + rank)"]
  K --> R
  R --> B["Boosts<br/>soft: + w_r · 2^(−Δt/h) + w_i · I<br/>hard and pinned: + w_i · I only"]
  B --> M{"agent given?"}
  M -- yes --> MB["inject hits into that voice<br/>at mind.recall_gain 0.5"]
  M -- no --> T["Top k"]
  MB --> T
  T --> X{"expand = 1?"}
  X -- yes --> L["Follow memory_links one hop"]
  X -- no --> H["Hits: id, kind, title, text, score, why"]
  L --> H
  H --> TO["touch: batched last_access bump"]
```

### P.4 A memory's life: states and transitions (§3–§5)

```mermaid
stateDiagram-v2
  direction LR
  [*] --> Candidate: soft experience item embedded
  Candidate --> Reinforce: not novel
  Reinforce --> Active: nearest memory strengthened
  Candidate --> Proposed: novel (within the 30/day budget)
  Proposed --> Active: memory_propose writes text
  [*] --> Active: explicit remember (owner, voice)
  state Active {
    [*] --> unverified
    unverified --> repeated: uses ≥ repeat_uses (plan 35 T1)
    repeated --> established: successes ≥ established_successes (T1)
  }
  Active --> Superseded: coalesced into a merged memory<br/>or fragmented into parts + index
  Active --> Archived: strength below the floor, or forget
  Active --> Pinned: pin
  Pinned --> Pinned: never decays, never merged away or split
  Superseded --> [*]: kept, its history resolves to the new id
  Archived --> [*]: kept, out of recall
```

**Hard memories** (the indexed baseline) never enter this path. They are versioned by their source, they never decay, and they are never candidates.

### P.5 Dreaming: the idle-time step loop (§9)

```mermaid
flowchart TB
  W["Librarian awake<br/>(real-time work: embed, novelty, ingest)"] --> I{"idle?<br/>no input 5 min, CPU < 30%,<br/>on AC, not paused (F12)"}
  I -- no --> W
  I -- yes --> Q["Take the next step, in priority order"]
  Q --> S1["1 · coalesce one cluster<br/>≥ 3 members, cos ≥ 0.85"]
  Q --> S1b["2 · fragment one mixed memory<br/>≥ 400 chars, parts < 0.6"]
  Q --> S2["3 · recompute centroids"]
  Q --> S3["4 · archive decayed memories and chunks"]
  Q --> S3b["5 · hypotheses: apply the cap"]
  Q --> S4["6 · catch-up indexing batch"]
  Q --> S5["7 · re-summarise changed files"]
  Q --> S6["4b (built, once per dream): labels, reflect, norms,<br/>test hypotheses, selfmod review"]
  S1 & S1b & S2 & S3 & S3b & S4 & S5 & S6 --> B{"Budget left?<br/>≤ 20 calls/hour<br/>and per-task daily"}
  B -- no --> Wait["Skip model steps until the budget resets"]
  B -- yes --> P["Publish dream.step"]
  P --> C{"Owner input, a voice turn,<br/>or CPU over the limit?<br/>(checked every 500 ms)"}
  C -- yes --> R["Stop between steps<br/>roll back a half-done step"] --> W
  C -- no --> Q
```

### P.6 The mind tick: activation and the working set (§6)

```mermaid
flowchart LR
  subgraph In["Injections"]
    I1["Lucy's inputs<br/>collector events, executions, F4 turns<br/>gain 1"]
    I2["Luke's inputs<br/>journal, plans, CC turns, owner questions<br/>gain 1"]
    I3["mind.share from the other voice<br/>gain 0.3, tagged"]
    I4["recall hits for this voice<br/>gain 0.5 (mind.recall_gain)"]
  end
  In --> A["Activation a_v(i)<br/>bounded in [0,1]"]
  A --> D["Lazy decay<br/>a · e^(−Δt/30 min)"]
  D --> T["Tick (every 15 s or on bus events)<br/>hop 1 and hop 2, top 20 out-edges, factor 0.5,<br/>skip stoplist, damp 1/log2(2+deg), stop below 0.05"]
  T --> WS["Working set W_v<br/>top 40 nodes"]
  WS --> CTX["Context for the next turn"]
  WS --> VIEW["views/mind.md (Mermaid, top 30)<br/>--mind graph, --thoughts"]
  T -. "4b (beta): jumps over kNN,<br/>anticipate prefetch" .-> WS
```

### P.7 A statement's life: belief states (§7–§8)

```mermaid
stateDiagram-v2
  direction LR
  [*] --> fact: written by collector, index or owner
  [*] --> hypothesis: written by a voice, the model or a task<br/>(only if conf ≥ 0.2)
  hypothesis --> confirmed: matching evidence from<br/>collector, index or owner
  hypothesis --> retired: below min_conf, or over the cap, weakest first<br/>(conf × decayed strength, oldest first)
  hypothesis --> contradicted: 4b test finds a trusted conflict (beta)
  fact --> contradicted: a newer fact conflicts<br/>(valid_to set, kept)
  confirmed --> contradicted: a newer fact conflicts
  note right of hypothesis: Two voices agreeing confirm nothing (anti-echo)
  note right of fact: Only fact and confirmed with a trusted source may act
```

### P.8 One turn of Lucy or Luke: context assembly (§10)

```mermaid
sequenceDiagram
  participant O as Owner
  participant V as Lucy or Luke (Claude Code)
  participant H as UserPromptSubmit hook
  participant L as Librarian (recall.sock)
  participant B as Bus and journal
  O->>V: types a prompt
  V->>H: hook runs before the prompt is sent
  H->>L: context(voice) within knowledge.hook_wait (1.0 s)
  alt librarian answers
    L-->>H: working memory, anticipated (≤ 10), focus tail (15), own stream tail (12), pending (≤ 1 ask)
    H-->>V: fenced as data, not instructions, ≤ 6 KiB
  else librarian down or slow
    H-->>V: "working memory unavailable — librarian not running"
  end
  H->>B: journal write (after printing)
  V->>V: thinks, may call recall / mind / facts / note / remember
  V->>B: Stop hook: head of the turn's text → stream.<voice>
  B->>L: the mind ingests the note
```

### P.9 Where each part of the paper is used

| Paper section | Used by | When | Result |
|---|---|---|---|
| §1 Embedding | indexers, proposer, recall, `similar` edges, fragment | every new chunk, memory, or query | the vectors everything else compares |
| §2 Retrieval | Lucy, Luke, Lazy (top 5), tasks (`recall` grant), Control, `--recall` | each question, and each hook that injects hits | ranked hits, with a keyword-only fallback |
| §3 Memory dynamics | the proposer, dreaming, recall (decay at read time) | on reinforcement, on read, and in each archive step | strength, maturity, archive |
| §4 Novelty | the proposer | for each soft experience item | a new memory, or a reinforcement |
| §4.3 Gate [built] | the task runner | before each gated background task call | the call, or `skipped: not novel` with the previous result kept |
| §4.4 Auto memories [built] | the proposer | for each novel item | an automatic memory, or a `memory` Decision |
| §14 Beta 2 / 3 | the librarian | signals, replays, dreaming | self-tuned values with explanations; stability, focus |
| §5 Coalesce and fragment | dreaming | when idle | fewer, cleaner memories; links re-pointed |
| §6 Mind graph | the mind loop, hooks, the views | on bus events and every 15 s | each voice's working set |
| §7 Grammar | collector narration, indexers, memories, chains, voices, `facts` | every statement written or tested | exact tests for chains; plain sentences for people |
| §8 Uncertain beliefs | voices, the model, dreaming | on write, and in dreaming | capped hypotheses; confirmations only from trusted sources |
| §9 Dreaming | the librarian | whenever the owner and the machine are idle | upkeep without slowing the machine |
| §10 Context | the hooks | every voice turn, startup, resume, compaction | a bounded, fenced context |
| §11 Performance | everyone | always | the bounds the never-freeze rule relies on (measured in 37) |
| §13.3 Self-modification | the 4b trial loop (beta) | when drift passes `selfmod.review_threshold` | one versioned, revertible change at a time |
| §F Formal model | tests (`test_inv_*`), reviewers, extensions | every change to the code | the invariants that must keep holding |

---

## 1. Embedding space and similarity

*Formal model:* $\hat{x}_m$ in §F.1; I11, I19.

### 1.1 Formulas

**Encoder.** all-MiniLM-L6-v2, a 6-layer sentence transformer with $d = 384$, run on onnxruntime on the CPU. The input is cut to `knowledge.max_tokens` = 256 tokens. For token states $h_1,\dots,h_T$ and attention mask $m_t \in \{0,1\}$ the sentence vector is the mask-weighted mean, then L2-normalised (`embed.py`, `MiniLM._batch`):

$$
e = \frac{\sum_{t=1}^{T} m_t\, h_t}{\sum_{t=1}^{T} m_t},
\qquad
\hat{e} = \frac{e}{\max(\lVert e \rVert,\ 10^{-12})}.
$$

**Similarity.** Cosine similarity, which for unit rows is a dot product:

$$
\cos(x,y) = \frac{x \cdot y}{\lVert x \rVert\,\lVert y \rVert} = \hat{x}\cdot\hat{y},
\qquad
\lVert \hat{x}-\hat{y} \rVert^{2} = 2 - 2\cos(x,y).
$$

So a cosine threshold is equivalent to a Euclidean ball on the unit sphere, and every "top-$k$ by cosine" is also a top-$k$ by distance.

**Normalisation guard** (`engine.py`, `unit_rows`). Rows are normalised in float64 and stored as float32. A row that isn't finite, or whose norm is below `MIN_NORM` $=10^{-12}$, has no direction. It is rejected (counted in `rejected`) and never stored or searched. A zero query returns no neighbours.

**Thresholds as angles.** Every similarity threshold in the design, ordered:

| Threshold | Name | Value | Angle $\arccos$ |
|---|---|---|---|
| merge (coalesce) | `memory.merge_similarity` | 0.85 | 31.8° |
| join a cluster | `memory.join` | 0.80 | 36.9° |
| neighbour counts as similar | `memory.novel_similarity` | 0.75 | 41.4° |
| novel vs every centroid | `memory.novel` | 0.72 | 43.9° |
| a memory's parts belong apart | `memory.fragment_split` | 0.60 | 53.1° |

The ordering $0.85 > 0.80 > 0.75 > 0.72 > 0.60$ matters, and §4–§5 use it. `mind.similar` (0.75, §6) sits with `novel_similarity`. All of these are calibrated to MiniLM's cosine distribution, and they move under `memory.thresholds.fast.*` / `mind.thresholds.fast.*` with unchanged values (plan 35 K-c, [built]); the flat keys stay readable as a fallback.

### 1.2 Parameters

| Name | Default | Meaning | Where set | Status |
|---|---|---|---|---|
| `knowledge.models.minilm` | pinned URL + sha256 | model and tokenizer files. An empty pin is refused, and the library runs keyword-only. | `config/lucytop.yaml` (denied in code) | [built] |
| `knowledge.max_tokens` | 256 | tokens read per text | `config/lucytop.yaml` | [built] |
| `knowledge.chunk_tokens` | 256 | target chunk size. Man pages are also cut at sections. | `config/lucytop.yaml` | [built] |
| `knowledge.embed_batch` | 32 | texts per ONNX run. Peak ~150 MB a batch at 256 tokens (attention $12 \times 256^2 \times 4$ B ≈ 3.1 MB plus FFN 1.5 MB per text and layer; 37 §3.6), not the ~400 KB per text the config comment counts | `config/lucytop.yaml` | [built] |
| `knowledge.threads` | 2 | intra-op threads | `config/lucytop.yaml` | [built] |
| `knowledge.idle_unload_s` | 600 | unload the session after this many idle seconds | `config/lucytop.yaml` | [built] |
| `MIN_NORM` | $10^{-12}$ | rows below this norm are rejected | code `engine.py` | [built] |
| `knowledge.embedder` | `minilm` | `minilm`, `ollama` or `none`; a switch is a `model` Decision | design 26 §4.10, plan 35 T3 | [built] |
| `knowledge.sort_by_length` | true | sort a batch by token count before padding | design 38 §3.4, plan 35 K-a | [built] |
| `knowledge.truncate.{statement,change}` | 64 tokens | per-kind cut for short texts | design 38 §3.1, K-a | [built] |
| `knowledge.spaces.fast.batch_awake` / `batch_idle` | 8 / 32 | batch while the owner works / under the dreaming gate | design 38 §3.4, K-a | [built] |
| `knowledge.spaces.<s>.query_wait` | 0.05 s (≥ 0.08 s if `long` ever moves to Qwen) | per-space query-embedding deadline | design 38 §3.2, §5 | [built] |
| `knowledge.spaces.<s>.query_prefix` | none for MiniLM and nomic | per-model query template | design 38 §3.7 | [built] |
| `knowledge.spaces.long.model` | nomic-embed-text (`knowledge.ollama_model`) | the `long` space's model | design 38 ruling 2 | [built], off until a Decision |
| `knowledge.spaces.long` | enabled false, idle_only, keep_alive −1, max_tokens 1024, batch_idle 32 | the `long` space's runtime | `config/lucytop.yaml` | [built]; `enabled` is repo-only |
| `knowledge.route` | every kind → `fast` | kind → space map | `config/lucytop.yaml` | [built]; a change re-embeds after a `model` Decision |

### 1.3 Embedding spaces [built: design 38, plan 35 K-a…K-e; `long` off until a `model` Decision]

No single embedder fits every kind (37 §3.6, measured on the M4 Pro):

| chunks/s | MiniLM-L6 ONNX, CPU, 2 thr | ollama all-minilm (GPU) | ollama nomic-embed-text (GPU, 768-d) |
|---|---|---|---|
| 64 tokens | 597 | 291 | 138 |
| 256 tokens | 119 | 49 | 64 |
| 512 tokens | 47 | refused | 34 |
| 1024 tokens | impossible (512 positions) | refused | 16 |
| query p50 | 3–4 ms | 36 ms | 11 ms |

**Spaces.** A space $\mathcal{S}$ is an index with one fixed model $f_{\mathcal{S}}$. A kind lives in exactly one space, by $\operatorname{route}: \text{kind} \to \mathcal{S}$, which is code over a config map:

| Space | Model | $d$ | `max_tokens` | Kinds | State |
|---|---|---|---|---|---|
| `fast` | MiniLM-L6 ONNX, CPU | 384 | 256 | memory, episode, journal, change, statement, file_summary, project, settings, lucytop_doc, manual, man | on (today's engine) |
| `long` | nomic-embed-text via ollama, GPU | 768 | 1024 | manual, man and long doc chunks once enabled | **off**; enabling is a Decision; idle-only and GPU-gated |
| none | — | — | — | the file map | FTS5 only |

**Never compare across spaces.** Vectors from different models aren't commensurable. Even ollama's all-minilm, with the same weights as the ONNX file, gives $\cos(f_{\text{onnx}}(x), f_{\text{ollama}}(x))$ with mean 0.997 and minimum 0.945. That is enough to move a pair across a threshold 0.05 wide. So every cosine predicate in §4–§6 is evaluated within one space, with that space's thresholds $\theta^{\mathcal{S}}$.

**Recall across spaces** is RRF over every list (§2), one vector list per searched space plus FTS5:

$$
\operatorname{rrf}(d) = \sum_{\mathcal{S} \in \Sigma(q)} \frac{\mathbb{1}[d \in L_{\mathcal{S}}]}{k_{\text{rrf}} + \operatorname{rank}_{L_{\mathcal{S}}}(d)} + \frac{\mathbb{1}[d \in L_k]}{k_{\text{rrf}} + \operatorname{rank}_{L_k}(d)},
$$

where $\Sigma(q)$ holds the spaces the request's kinds need, or all enabled spaces. Rank fusion needs no score calibration across models, which is why spaces compose without a learned mixer. A space whose query embedding misses `knowledge.spaces.<s>.query_wait` (0.05 s) is skipped (`why` gains `+<s> skipped`), so the latency bound stays $\max(\text{fast}, \text{FTS5})$.

**Memories stay in `fast` for good** (23, ruling 1). Novelty, joining, merging and splitting compare memories with each other, so all memories need one $f$. Moving them is a re-embed of every memory: a Decision, with I19 recomputed.

**Cost of `long`** (38 §3.6): ~0.3 GB of GPU memory with the model pinned; 3 KB of vectors per chunk against 1.5 KB; a second snapshot file.

**The model for `long` is nomic-embed-text** (38 ruling 2). Qwen3-Embedding-0.6B was measured as the candidate upgrade (37 §3.6, 38 §3.7):

| | nomic-embed-text | Qwen3-Embedding-0.6B |
|---|---|---|
| parameters, $d$, context | 137M, 768, 8k | 596M (Q8_0), 1024, 32k |
| chunks/s at 256 / 1024 / 2048 tokens | 64 / 16 / — | 18.6 / 4.5 / 2.0 |
| query p50 | 11 ms | 47 ms (with its instruction prefix) |
| 100k chunks of 1024 tokens | ~1.7 h | ~6 h, idle-only |
| GPU memory pinned / vectors per chunk | ~0.3 GB / 3 KB | ~0.7 GB / 4 KB |

Qwen costs ~3.6× nomic's GPU time. Its 47 ms query fits only with `query_wait` ≥ 0.08 s, and it needs a per-model query template (`knowledge.spaces.<s>.query_prefix`; documents go in plain). It comes in only through a `model` Decision, which re-embeds the `long` kinds only, after the 4b recall probes have compared the two on the owner's own questions. Retrieval quality on LucyTop's content isn't measured for either model.

**Truncated dimensions are a different index.** Qwen is a Matryoshka (MRL) model, so its vectors can be cut to a prefix and renormalised. Against the full 1024-d vectors, the top-10 overlap $\lvert T_{1024} \cap T_{d'} \rvert / 10$ is 0.83 at $d' = 512$, 0.76 at 384 and 0.71 at 256 (37 §3.6, 8 queries over 256 passages). That measures rank change, not quality. A cut vector is a different $f$ under the never-mix rule, with its own thresholds, so `long` would store 1024-d unless a quality probe shows otherwise.

### 1.4 Theory note

Mean-pooled, normalised sentence embeddings come from Sentence-BERT (Reimers & Gurevych 2019). MiniLM is a distilled transformer (Wang et al. 2020). Cosine on the unit sphere is the standard metric for these models.

**A caution for tuning.** Transformer embeddings are anisotropic (Ethayarajh 2019): unrelated texts rarely score near 0, and the useful range is compressed. The thresholds above are design defaults, not calibrations. **Proposal:** once there's real data, read the empirical distribution of nearest-neighbour cosines per kind family, and check each threshold against a percentile of it (for example, "join" near the 90th percentile of same-topic pairs). Thresholds stay draft-only.

---

## 2. Retrieval

*Formal model:* `recall` (query) and `touch` in §F.2; I17.

### 2.1 Formulas

`recall(query, kinds, k, since, agent, expand)` **[built: plan 29 Task 7]**:

1. Embed the query to get $\hat{q}$.
2. **Vector list** $L_v$: the top 50 by $\hat{q}\cdot\hat{x}$ over the matrix, masked by `kinds`, `since` and `archived = 0`. It uses exact `argpartition`, then a stable sort of the 50.
3. **Keyword list** $L_k$: FTS5 `bm25` top 50. The query is bounded: at most 8 terms, stop words dropped, `LIMIT 50`. The tokenizer is `porter unicode61` over the columns title, path and body.
4. **Reciprocal rank fusion** (ranks start at 1; a document missing from a list contributes nothing from it):

$$
\operatorname{rrf}(d) = \sum_{L \in \{L_v, L_k\}} \frac{1}{k_{\text{rrf}} + \operatorname{rank}_L(d)}, \qquad k_{\text{rrf}} = 60.
$$

5. **Boosts.** For soft items:

$$
\text{final}(d) = \operatorname{rrf}(d) \;+\; w_r\, 2^{-\Delta t_d / h_{\text{kind}(d)}} \;+\; w_i\, I(d).
$$

   For hard items (the baseline, true by source) and pinned items, **there is no recency term**:

$$
\text{final}(d) = \operatorname{rrf}(d) + w_i\, I(d).
$$

6. Keep the top $k$. With `expand=1`, follow `memory_links` one hop. `last_access` is bumped in batches.
7. When `agent` is given **[built]**, inject the hits into that voice's activation at `mind.recall_gain` (0.5). There is no score lift for hits already active: 26's `mind.recall_boost` was not built.
8. **Rerank [built: plan 35 T2 with K-b]**. When `rerank` is set (never by tasks or routing), the top $n_r$ = `knowledge.rerank.top` (30) are reordered by

$$
\text{final}'(d) = (1-w)\,\frac{\text{final}(d)}{\max_{d'}\text{final}(d')} + w\,\hat{q}\cdot\hat{x}_d,
$$

   using the hits' **stored** vectors in their own space, so there is no re-embed and it costs microseconds. The re-embed version would have taken 0.11–0.25 s of the 0.3 s `recall_wait` (37 §3.7). Past the deadline the order is kept and `why` gains `+rerank skipped`. No cross-encoder in the beta.

**BM25** as FTS5 computes it, with SQLite's built-in constants $k_1 = 1.2$ and $b = 0.75$:

$$
\operatorname{bm25}(d,q) = \sum_{t \in q} \operatorname{idf}(t)\,\frac{f(t,d)\,(k_1+1)}{f(t,d) + k_1\left(1 - b + b\,\frac{|d|}{\overline{|d|}}\right)}.
$$

FTS5 returns it negated, so "lower is better". Only the rank enters RRF.

**Scale analysis.** RRF scores are small:

| Case | RRF score |
|---|---|
| ranked 1st in both lists | $2/61 \approx 0.0328$ |
| ranked 1st in one list only | $1/61 \approx 0.0164$ |
| ranked 50th in one list only | $1/110 \approx 0.0091$ |

Any boost weight of order 1 would swamp fusion entirely. With $w_r = 0.016$, a fresh item gets the same lift as one first place in a list. The built defaults are $w_r = w_i = 0.01$: a brand-new item gains about 0.6 of one first place, and the boost can reorder neighbours but not overturn agreement between both lists.

**Fallback.** When `recall.sock` doesn't answer within `knowledge.recall_wait`, the caller runs FTS5 only, bounded by `knowledge.fallback_wait` (0.2 s, an SQLite progress handler): $\text{final} = 1/(60+\operatorname{rank}_{L_k})$, every hit gets `why="keywords"`, and a notice says so.

**Measured** (37 §3.1, the beta's `search()` over synthetic libraries, 256-token chunks, Zipf vocabulary):

| Items | vector top-50 p50 | FTS5 p50, content words | FTS5 p50, with common words | hybrid p50 / p95, content |
|---|---|---|---|---|
| 10k | 0.10 ms | 1.2 ms | 16.6 ms | 5.8 / 7.0 ms |
| 50k | 0.54 ms | 5.1 ms | 82.8 ms | 11.4 / 17.0 ms |
| 200k | 3.05 ms | 22.0 ms | 354.6 ms | 45.9 / 91.3 ms |
| 1M | 21.0 ms | 140.7 ms | 1,812 ms | 146 / 287 ms |

BM25 with `OR` scores every document matching *any* term before `LIMIT`, so its cost is linear in the summed document frequencies $\sum_{t\in q}\operatorname{df}(t)$. That makes the keyword leg, not the vector leg, the one that sets the latency. **The deadline gap** (37 R2): the librarian's `answer()` runs `search()` with no deadline, so at ≥ 200k with common words the caller gives up at 0.3 s, its fallback is cut at 0.2 s with an empty keyword leg, and recall returns nothing. **Proposal** (from 37): a deadline in `answer()`, dropping terms with high $\operatorname{df}$, and an `AND` pass before `OR`.

**Usage score** for files **[built]** (`indexers/usage.py`, signals $\sigma \in \{\text{spot}, \text{journal}, \text{shell}, \text{git}\}$):

$$
U(f) = \sum_{\sigma} w_\sigma \sum_{e \in E_\sigma(f)} x_e \; 2^{-\operatorname{age}(e)/h_U},
\qquad x_e = \begin{cases}\log(1 + \texttt{kMDItemUseCount}) & \sigma = \text{spot}\\ 1 & \text{otherwise}\end{cases}
$$

A file is summarised when $U(f) \ge$ `knowledge.summary_threshold`. Its summary decays once $U$ falls below half the threshold.

### 2.2 Parameters

| Name | Default | Meaning | Where set | Status |
|---|---|---|---|---|
| vector list size | 50 | candidates from the engine | plan 29 Task 7 (code constant) | [built] |
| FTS list size | 50, at most 8 terms | candidates from FTS5 | plan 29 Task 7 | [built] |
| $k_{\text{rrf}}$ | 60 | RRF constant | plan 29 Task 7; Cormack et al. | [built] |
| `knowledge.half_life_days.*` | default 30 d, episode 7 d, memory 60 d; `knowledge.half_life.file_summary` 30 d. Hard and pinned: none. | recency half-life per kind | `config/lucytop.yaml` (26 §4.5's per-kind list is superseded) | [built] |
| $w_r$ = `knowledge.w_recency` | 0.01 | recency weight | `config/lucytop.yaml` | [built] |
| $w_i$ = `knowledge.w_importance` | 0.01 | importance weight, applied to $I$ clipped to $[0,1]$ | `config/lucytop.yaml` | [built] |
| $I(d)$ (importance) | column `chunks.importance`, default 0; no indexer sets it yet, so the term is 0 today | per-chunk importance | plan 29 Task 2 schema | **Proposal:** pinned or explicit 1, owner-touched 0.7, default 0.3 |
| `mind.recall_gain` | 0.5 | activation injected into the asking voice for each hit | `config/lucytop.yaml` | [built] |
| `knowledge.fallback_wait` | 0.2 s | bound on the caller's keyword-only search | `config/lucytop.yaml` | [built] |
| `knowledge.recall_candidates` / `query_terms` | 50 / 8 | list sizes | `config/lucytop.yaml` | [built] |
| `knowledge.recall_wait` | 0.3 s | socket deadline before the FTS fallback | design 26 §4.2, plan 29 | [built] |
| `knowledge.max_clients` | 8 | recall socket clients | `config/lucytop.yaml` | [built] |
| `knowledge.usage.w_spot`, `w_journal`, `w_shell`, `w_git` | 1.0 each | signal weights | `config/lucytop.yaml` | [built] |
| `knowledge.usage.half_life_days` | 14 | $h_U$ | `config/lucytop.yaml` | [built] |
| `knowledge.usage.days` | 30 | how far back journal and git are read | `config/lucytop.yaml` | [built] |
| `knowledge.summary_threshold` | 3.0 | $U$ needed for a summary | `config/lucytop.yaml` | [built]. Check against the live distribution: about the top 1–3% of used files should qualify within 50/day. |
| `knowledge.rerank.top` | 30 | hits reranked | plan 35 T2 | [built] |
| `knowledge.rerank.weight` $w$ | 0.5 | weight of the stored-vector cosine | `config/lucytop.yaml` | [built]. Inside the proposed 0.3–0.5; check it on the 4b probes |
| `knowledge.recall_deadline` | 0.25 s | the librarian's own answer deadline; past it, the keyword leg alone with a notice (37 R2) | `config/lucytop.yaml` | [built] |
| cross-encoder rerank (ms-marco-MiniLM-L-6) | — | — | design 26 §4.6; out of plan 35 | [later] |

### 2.3 Theory note

Hybrid lexical and dense retrieval is standard practice: dense vectors catch paraphrase, and BM25 catches exact flags, file names and error strings (Robertson & Zaragoza 2009). RRF (Cormack, Clarke & Büttcher 2009) fuses ranks, not scores, so it needs no calibration between cosine and BM25. $k=60$ is the paper's constant, and it flattens the head enough that agreement between the two lists matters more than either list's first place.

Recency with a half-life follows the Ebbinghaus forgetting curve in its exponential form. Generative Agents (Park et al. 2023) scores memories as a weighted sum of recency, importance and relevance. LucyTop keeps that additive form, but takes "relevance" from RRF instead of from raw cosine.

**Deviations.**
1. Hard memories have no recency at all: they are versioned, not forgotten.
2. Human forgetting is closer to a power law (Wixted & Ebbesen 1991; Anderson & Schooler 1991). A single exponential per kind is a simplification. Reinforcement, which restarts the clock (§3), makes the aggregate curve heavier-tailed than one exponential.

---

## 3. Memory dynamics

> **Doc 51 (Dec 14):** strength and maturity below are built on `main`; Beta 2 replaces them with accessibility (use that helped, spread over time, decaying) and confidence (evidence or the owner only). Remembered is not true.

*Formal model:* $M$, $s_m(t)$; `remember`, `reinforce`, `decay`, `archive`, `pin` in §F.2; I8, I9, I10, I16.

### 3.1 Formulas

A memory $m$ is fluid text with `strength`, `half_life`, the counters `uses`, `successes` and `failures`, `maturity`, `status` (`active`, `archived` or `superseded`), and `history` (plan 29 correction 5).

**Decay** is computed at read time, never by a timer:

$$
s_m(t) = s_m(t_0)\; e^{-\,(t-t_0)\ln 2 / h_m} = s_m(t_0)\, 2^{-(t-t_0)/h_m},
$$

where $t_0$ is the last reinforcement (`last_used`), $h_m$ = `memory.half_life_days` (30 d), or `memory.explicit_half_life_days` (180 d) for a memory the owner or a voice asked for explicitly. Pinned and hard memories have $h_m = \infty$, so $s$ stays constant.

**Archive floor.** During dreaming, a soft memory with $s_m(t) < \theta_{\text{arch}}$ is archived, never deleted. From strength $s_0$, the time until archive is

$$
\Delta t^{*} = h_m \log_2\!\frac{s_0}{\theta_{\text{arch}}}.
$$

With the built defaults ($s_0$ = `memory.initial_strength` 1.0, $\theta$ = `memory.archive_floor` 0.05): $h = 30$ d gives $\Delta t^* \approx 130$ d, and an explicit memory ($h = 180$ d) lasts about 778 d (2.1 years) unused.

**Reinforcement.** A non-novel item reinforces its nearest memory (§4): $\text{uses} \leftarrow \text{uses}+1$, the source is appended, $t_0 \leftarrow t$, and "strength up" **[built]**, in the same saturating form as Hebbian learning (§6), `memory.reinforce_form: saturating` (the alternative `additive` is $\min(1, s+\alpha)$):

$$
s \leftarrow s(t) + \alpha\,\bigl(1 - s(t)\bigr), \qquad \alpha = \texttt{memory.reinforce} = 0.2,
$$

so that after $n$ reinforcements with no decay, $s_n = 1 - (1-\alpha)^n (1-s_0)$, which stays bounded by 1.

**Maturity** (08 §5.5, 26 §6a.7) is a monotone state machine on the counters. The counters and the `maturity` column are built; the promotion (`succeed`, `promote`) is built (plan 35 T1; it runs inside `reinforce` and `succeed`), and I16 says it never demotes (`test_inv_16_maturity_monotone_with_succeed`):

```mermaid
stateDiagram-v2
  [*] --> unverified: created (novel or explicit)
  unverified --> repeated: uses ≥ memory.repeat_uses
  repeated --> established: successes ≥ memory.established_successes
  unverified --> archived: s(t) < floor
  repeated --> archived: s(t) < floor
  established --> archived: s(t) < floor
  unverified --> superseded: coalesced / fragmented
  repeated --> superseded: coalesced / fragmented
  established --> superseded: coalesced / fragmented
```

A **verified effect**, meaning a matching row in `changes` within `memory.effect_window`, counts as a success and raises confidence. It is not a gate.

**Hard cap.** Memory rows are never evicted. Dreaming's archive pass bounds them, and so does `memory.max_rows` (100,000): over it, the oldest archived memories have their `history` compacted first.

### 3.2 Parameters

| Name | Default | Meaning | Where set | Status |
|---|---|---|---|---|
| `memory.half_life_days` | 30 d | $h_m$ for soft memories (strength) | `config/lucytop.yaml` | [built] |
| `memory.explicit_half_life_days` | 180 d | $h_m$ for explicit memories | `config/lucytop.yaml` | [built] |
| `knowledge.half_life_days.memory` | 60 d | recency half-life of memory hits in recall (§2), separate from strength | `config/lucytop.yaml` | [built] |
| `memory.initial_strength` | 1.0 | $s_0$ | `config/lucytop.yaml` | [built] |
| `memory.archive_floor` | 0.05 | $\theta_{\text{arch}}$ | `config/lucytop.yaml` | [built] |
| soft-chunk archive floor | **not yet set** for experience chunks in general (26 named `knowledge.archive_floor`; 29 doesn't name one). File summaries have one: `knowledge.summary_archive_below` 0.25 of the decayed weight | floor for experience chunks | design 26 §4.5 | **Proposal:** reuse `memory.archive_floor` |
| `memory.reinforce` / `reinforce_form` | 0.2 / saturating | $\alpha$ and its form | `config/lucytop.yaml` | [built] |
| `memory.repeat_uses` | 3 | unverified → repeated | `config/lucytop.yaml` | [built] (the proposal) |
| `memory.established_successes` | 3 | repeated → established | `config/lucytop.yaml` | [built] |
| `memory.link_discount` | 0.5 | a memory reached through a link scores this share of the hit that led to it | `config/lucytop.yaml` | [built] |
| `memory.effect_window` | 10 min | window for a verified effect | design 26 §6a.2, plan 29 | [built] |
| `memory.max_rows` | 100,000 | hard cap on memory rows | `config/lucytop.yaml` | [built] |
| `memory.asks_per_day` | 3 | "remember this?" asks per day | design 26 §4.5 | [built] |
| `memory.ask_ttl_hours` | 24 | an unanswered ask expires | design 26 §6a.3 | [built] |
| `memory.ask_patterns` | list in config ("always", "never", "I prefer", "from now on", "don't …") | owner-preference triggers | design 26 §4.5 | [built] |

### 3.3 Theory note

**Two systems.** The hard/soft split follows complementary learning systems (McClelland, McNaughton & O'Reilly 1995): a slow, stable store (the baseline, versioned by source) beside a fast, plastic one (experience), with consolidation between them during offline periods (dreaming, §9).

**Reconstructive memory.** Memories that are "fluid text, rewritten on consolidation, history kept" take Bartlett's (1932) view that remembering reconstructs rather than replays.

**Deviations.**
1. CLS has the slow system learn *from* the fast one by interleaved replay. In LucyTop the slow store changes only when its source changes. What experience slowly turns into is the `norms` documents (plan 35 T6, [built]), not the baseline.
2. Reinforcement restarts the decay clock, which is the spacing effect in its simplest form. LucyTop doesn't model spacing intervals explicitly. Beta 3 replaces this with stability that grows with spaced use (§14.5, 45 #2).

---

## 4. Novelty and online clustering

*Formal model:* $C$; `candidate` in §F.2; I9, I19.

### 4.1 Formulas

**Candidates.** Every soft experience item $x$ the librarian embeds is a candidate: episode digests, Lazy answers and findings, voice turn heads, change batches and task results. **Hard items are never candidates.**

**Neighbour count** within the same kind family $F(x)$:

$$
N(x) = \bigl|\{\, y \in \mathcal{S} : F(y) = F(x),\ \cos(x,y) \ge \theta_{\text{sim}} \,\}\bigr|,
\qquad \theta_{\text{sim}} = 0.75.
$$

**Centroid distance:**

$$
D(x) = \max_{c \in \mathcal{C}} \cos(x, c).
$$

**Novelty rule** (design 26 §6a.2, plan 29 Task 8). Both conditions must hold:

$$
\operatorname{novel}(x) \iff N(x) < n_{\min} \;\wedge\; D(x) < \theta_{\text{novel}},
\qquad n_{\min} = 3,\ \theta_{\text{novel}} = 0.72.
$$

- **Novel:** queue the task `memory_propose`, which writes `{text, form, links}`. The new memory starts `unverified`.
- **Not novel:** reinforce the nearest memory, $\arg\max_{m} \cos(x, m)$ (§3), and note it as a merge candidate.

**Online leader clustering** (plan 29 Task 8; the Hartigan 1975 "leader" algorithm). For a new memory vector $\hat{x}$:

$$
j^{*} = \arg\max_{j} \cos(\hat{x}, c_j);\qquad
\begin{cases}
\text{join } j^{*} & \text{if } \cos(\hat{x}, c_{j^*}) \ge \theta_{\text{join}} = 0.80\\
\text{start a new cluster with } c = \hat{x} & \text{otherwise}
\end{cases}
$$

**Centroid update.** "Updated incrementally" is stated in the design. The form below is the natural spherical-mean reading, marked here as the intended implementation. Keep the running mean $\mu_j$ and the count $n_j$, and use the normalised mean for cosine:

$$
\mu_j \leftarrow \mu_j + \frac{\hat{x} - \mu_j}{n_j + 1},\qquad n_j \leftarrow n_j + 1,\qquad c_j = \frac{\mu_j}{\lVert \mu_j \rVert}.
$$

Centroids are stored in `meta` and recomputed exactly from their members during dreaming, $c_j = \operatorname{normalize}\bigl(\sum_{m \in j} \hat{m}\bigr)$, which removes the drift and the order dependence of single-pass leader clustering.

**The dead band.** Because $\theta_{\text{novel}} = 0.72 < \theta_{\text{join}} = 0.80$, an item with $0.72 \le D(x) < 0.80$ is *not* novel, so it reinforces rather than creating a memory, but it would not have joined that cluster either. This gives hysteresis: near-misses strengthen what exists instead of spawning new clusters at the edges.

**Cost per item:** $N(x)$ is one masked top-$k$ search, $O(|\mathcal{S}|\,d)$, or about 2 ms at 200k. $D(x)$ is $O(|\mathcal{C}|\,d)$, which is negligible.

**First days.** An empty store makes everything novel. The task budget (`tasks.memory_propose.calls_per_day` = 30) is what bounds the flood. The test is `test_novelty_budget_on_empty_store`.

### 4.2 Parameters

| Name | Default | Meaning | Where set | Status |
|---|---|---|---|---|
| `memory.novel_min_neighbours` | 3 | $n_{\min}$ | plan 29 Task 8, design 26 §6a.2 | [built] |
| `memory.novel_similarity` | 0.75 | $\theta_{\text{sim}}$ | plan 29 Task 8 | [built] |
| `memory.novel` | 0.72 | $\theta_{\text{novel}}$ | plan 29 Task 8 | [built] |
| `memory.join` | 0.80 | $\theta_{\text{join}}$ | plan 29 Task 8 | [built] |
| kind family $F$ | **not yet set** | which kinds count as neighbours of each other | design 26 §6a.2 | **Proposal:** {episode digest, change batch}, {Lazy answer, finding}, {voice turn head, task result} |
| `tasks.memory_propose.calls_per_day` | 30 | budget for new memories | plan 29 Task 8 | [built] |

All thresholds are draft-only for the owner and the voices. Self-modification may move them within code-fixed ranges (plan 35 T9 `selfmod.SCOPE`, [built], §13.3), in the `fast` space's keys `memory.thresholds.fast.*` (K-c).

### 4.3 The novelty gate before background LLM calls [built: plan 35 correction 10; 23 "Local embedding gate before LLM calls"]

The same test as §4.1, aimed at spending instead of remembering: a gated background task calls its model only when its input says something new. A task is gated when its entry in `config/data/tasks.yaml` has a `gate` mapping; its settings are `tasks.gate` overlaid with its own.

**Gate on a task $t$.** Let $e(\cdot)$ be the `fast` embedding (MiniLM, ~4 ms, §11.1, asked of the librarian's `similar` request within `gate.wait` 1.0 s). The input is split into items $x_1,\dots,x_n$: one item, or the elements of a list input. At most `gate.max_texts` (32) are embedded, evenly spaced; any item outside that sample counts as new. Each item is masked and cut to `gate.text_chars` (1000). $H_t$ is the task's ring of recent input vectors: the last `gate.window` (64), added only when a run ends done. A task whose gate names a `subject` (a file path, an item or cluster id) keeps one ring per subject of `gate.subject_window` (4) vectors, with at most `gate.subjects` (256) rings, least recently used dropped. An item is compared only with its own subject's ring.

$$
\operatorname{old}(x_i) \iff \max_{h \in H_t(x_i)} \hat{e}(x_i)\cdot \hat{h} \ge \theta_g = \texttt{gate.similar} = 0.95,
\qquad \nu_t(x) = \frac{\lvert\{ i : \neg\operatorname{old}(x_i) \}\rvert}{n}
$$

$$
\operatorname{skip}_t(x) \iff H_t \ne \varnothing \;\wedge\; \bigl(\nu_t(x) = 0 \;\vee\; (n > 1 \wedge \nu_t(x) < \nu_{\min} = \texttt{gate.min\_new} = 0.1)\bigr).
$$

With subjects, a batch is skipped only when every subject in it is. A skip keeps the previous result, journals "unchanged", and writes `llm_calls` outcome `skipped: not novel`, which counts toward no budget.

**Fail-open.** If the librarian is absent, slow (past `gate.wait`) or keyword-only, $\operatorname{skip}_t \equiv$ false and the call runs as before. The gate applies only to background tasks, never to Lucy's, Luke's or Lazy's answers to the owner. In the formal model it is a guard on the runner's `start`. It can only remove calls, never add one or change a result, so it is a conservative extension (§F.5), and I1–I21 are untouched.

**Not built from 23's text.** The local-first classification vote (Lazy's classify by nearest labelled examples, with a margin) has no config key or code on `main`. Its proposal stays: $k = 7$, margin 0.3–0.5. The gate settings are the owner's: `tasks.*` is outside selfmod's scope.

**What it saves, measured.** For a task with $c_t$ calls a day and skip rate $p_t$ (`plane/tasks.py` `gate_counts`), the saving is $p_t c_t \bar{b}_t$ for mean call bytes $\bar{b}_t$. The cost is one embed of at most 32 items plus $|H_t|$ dot products, a few ms. The risk is a **false skip**, for example the same log line with a different port, which embeds at cosine near 1. That is why Beta 2 adds surprise to the gate (§14.4): a cap of 10 consecutive skips, and at least one real call a day.

| Name | Default | Meaning | Status |
|---|---|---|---|
| `tasks.gate.enabled` | true | a task with a `gate` mapping is gated unless it sets false | [built] |
| `tasks.gate.similar` $\theta_g$ | 0.95 | an item is old at this cosine to a recent input (the proposal was 0.92–0.97) | [built] |
| `tasks.gate.min_new` $\nu_{\min}$ | 0.1 | share of new items a batch needs (the proposal was 0.05–0.15) | [built] |
| `tasks.gate.window` | 64 | recent input vectors per task | [built] |
| `tasks.gate.wait` / `max_texts` / `text_chars` | 1.0 s / 32 / 1000 | fail-open deadline; sample size; characters per item | [built] |
| `tasks.gate.subject_window` / `subjects` | 4 / 256 | per-subject ring size; rings kept per task | [built] |
| `tasks.gate.max_skips`, one real call a day | not in config | false-skip guards | [beta 2] plan 46 T10a: 10, and 1 per 24 h, floors in code |
| classify vote $k$ / margin | not built | local-first classification | **Proposal:** $k$ = 7, margin 0.3–0.5 |

### 4.4 Automatic memories [built: 23 "Automatic memories for small or highly unique items", Dec 14]

An owner-approved exception to "experience becomes a memory only through an approved proposal". It covers memories only, never actions. For a novel item $x$ (§4.1), with the gate $g$ open (`memory.auto.enabled`, not paused by F12, under `memory.auto.per_day` when that is non-zero, and the guard not refusing the text):

$$
\operatorname{auto}(x) =
\begin{cases}
\text{small} & \lvert x \rvert \le \texttt{memory.auto.max\_chars} = 200\\
\text{unique} & \max\bigl(\max_m \cos(x,m),\ \max_{y \ne x,\ \text{soft}} \cos(x,y)\bigr) \le \texttt{memory.auto.max\_similar} = 0.5\\
\text{Decision path} & \text{otherwise}
\end{cases}
$$

The unique test uses the `fast` space. Without the engine it is never unique (fail closed), while small needs no vector. A small item is kept as its masked text with no model call. A unique long item is written by `memory_propose` and kept directly.

An automatic memory is soft, source `auto`, never pinned and explicit = false, so it decays at $h_m$ = 30 d and is archived like any other memory, never deleted. Its statements are hypotheses from `auto`, so it can never act. It is journaled and narrated ("remembered: …"). Control → Knowledge lists the last `recent_hours` (24) of them, at most `recent_rows` (20), with `F` to forget and `p` to pin.

**The band between the two thresholds.** An item with $0.5 < \max\cos$ and $\lvert x\rvert > 200$ still goes through a Decision. Unique sits far below $\theta_{\text{novel}}$ = 0.72, so an automatic memory is one that would found a new cluster in any case (§4.1). Growth is uncapped by ruling (`per_day` 0, owner: "no cap on memories"); decay, archive and `memory.max_rows` 100,000 are what bound it.

| Name | Default | Meaning | Status |
|---|---|---|---|
| `memory.auto.enabled` | true | the switch | [built], owner-only |
| `memory.auto.max_chars` | 200 | small | [built], owner-only |
| `memory.auto.max_similar` | 0.5 | highly unique (fast space) | [built], owner-only |
| `memory.auto.per_day` | 0 (unlimited) | cap; past a non-zero cap items go to a Decision | [built], owner-only |
| `memory.auto.recent_hours` / `recent_rows` | 24 / 20 | the undo list in Control | [built] |

`memory.auto.*` is never in selfmod's scope (23).

### 4.5 Theory note

Novelty as distance from what is already stored matches 23: "away from existing clusters of other memories in the semantic vector store". The two-part test, a density condition ($N$) and a prototype condition ($D$), mirrors density-based novelty detection with a prototype check (Markou & Singh 2003). It also behaves like ART's vigilance parameter (Carpenter & Grossberg 1987): $\theta_{\text{join}}$ plays the vigilance role, deciding whether an input resonates with a category or founds a new one.

**Deviation.** ART adapts prototypes only on resonance. LucyTop also recomputes them offline, which is closer to mini-batch spherical $k$-means (Dhillon & Modha 2001) run during idle time.

---

## 5. Consolidation (coalesce) and fragmentation

*Formal model:* `coalesce`, `fragment`, $\operatorname{res}$ in §F.2; I6, I7, I8, I15.

### 5.1 Coalesce [built: plan 29 Task 9]

**Criterion.** A memory cluster with at least $\text{merge\_min} = 3$ members whose members are close, $\cos \ge \theta_{\text{merge}} = 0.85$, is merged by the task `memory_coalesce` into **one** consolidated memory.

"Members close" had two readings:
- complete linkage: $\min_{a,b \in M} \cos(a,b) \ge 0.85$ (strict, $O(|M|^2)$);
- centroid: $\cos(m, c_M) \ge 0.85$ for all $m \in M$ (looser, $O(|M|)$).

**Built: complete linkage** (`dream.py`: "pairwise at least `memory.merge_similarity` alike"), over at most `dream.group_max` (50) members nearest the centroid, so the pairwise cost is bounded by $50^2/2$. A member set already sent (`dream.coalesced`, the last `dream.seen_keep` 500 kept) or a cluster unchanged since it was examined is skipped.

**The owner approves the text.** `memory_coalesce` and `memory_fragment` only *propose* their text as a `memory` action. The owner approves it at an owner door, and `memory.coalesce` / `memory.fragment` then apply it in one transaction. Geometry chooses what to merge or split, the model writes the text, and the owner accepts it.

**Counter merging.** For originals $M$ and result $m^{*}$:

$$
\text{uses}^{*} = \sum_{m\in M}\text{uses}_m,\quad
\text{successes}^{*} = \sum_{m\in M}\text{successes}_m,\quad
\text{failures}^{*} = \sum_{m\in M}\text{failures}_m,
$$

$$
\text{sources}^{*} = \bigcup_{m\in M}\text{sources}_m,\quad
\text{links}^{*} = \bigcup_{m\in M}\text{links}_m,\quad
\text{maturity}^{*} = \max_{m\in M}\text{maturity}_m.
$$

The result's `history` keeps the originals' texts. Each original is set to `superseded` with `supersedes` pointing to $m^{*}$, **in one transaction**, so a half-done coalesce rolls back (`test_half_done_coalesce_rolls_back`). Pinned memories are never archived. They may be merged *into*, and they stay.

The consolidated strength is the **maximum** of the decayed strengths, $s^{*} = \max_{m\in M} s_m(t)$ **[built]** (§F.2 `coalesce`), so consolidation never weakens the strongest member. **Proposal (later):** a noisy-OR, $s^{*} = 1 - \prod_{m\in M}(1 - s_m(t))$, which also rewards agreement.

### 5.2 Fragment [built: plan 29 Task 7b additions]

**Split criterion.** Let memory $m$ have text length $\lvert m \rvert$ (in characters) and parts $p_1,\dots,p_n$: its sentences, or its statements when it has a formal face. Embed each part to get $\hat{p}_i$, and cluster the parts by the leader rule at threshold $\theta_{\text{frag}} = 0.6$ into groups $G_1,\dots,G_r$ with centroids $g_a$. Then

$$
\operatorname{split}(m) \iff \lvert m\rvert \ge 400 \;\wedge\; r \ge 2 \;\wedge\; \forall a \ne b:\ \cos(g_a, g_b) < \theta_{\text{frag}} \;\wedge\; \neg\operatorname{pinned}(m).
$$

**Cohesion.** An equivalent way to read it: define the intra-memory cohesion

$$
\kappa(m) = \min_{\text{2-partitions } (A,B)} \cos\bigl(\operatorname{centroid}(A), \operatorname{centroid}(B)\bigr).
$$

A memory is cohesive when $\kappa(m) \ge 0.6$. Below that, it is about two or more things.

**Result.** The task `memory_fragment` (budget 10/day) writes the parts $q_1,\dots,q_r$ as memories, plus one `index` memory $\iota$ with links $q_a \xrightarrow{\text{part\_of}} \iota$. The original is archived with `supersedes`, in one transaction.

**No thrash between the two.**
- Merging requires pairwise similarity 0.85 *between memories*. Splitting requires parts below 0.6 *within one memory*.
- The 0.25 gap is wide, but sentence vectors are noisier than whole-text vectors, so a merged memory could in principle score below 0.6 internally.
- Built guard: a memory already examined for a split (by id and text hash, `dream.fragmented`) is not examined again until its text changes, and a member set already sent to coalesce is not sent again.
- **Proposal (still open):** don't fragment a memory within `memory.fragment_cooldown_days` (**not yet set**; propose 7–14 d) of its creation by coalesce, and don't coalesce a fragment back into its siblings while they share an index memory.

### 5.3 Link re-pointing as a graph operation

Let the link graph be $L = (V_{\text{mem}}, E_L)$, with typed edges `part_of`, `about`, `supports`, `contradicts`, `derived_from` and `follows`.

**Coalesce is edge contraction.** The set $M$ collapses to $m^{*}$:

$$
(u, v) \mapsto (\pi(u), \pi(v)),\qquad \pi(x) = \begin{cases} m^{*} & x \in M\\ x & \text{otherwise}\end{cases}
$$

Self-loops $(m^{*}, m^{*})$ are dropped. Parallel edges of the same kind are combined; the rule is **not yet set**. **Proposal:** take the maximum weight, which is idempotent and keeps weights in $[0,1]$.

**Fragment is vertex splitting.** Edges into $m$ are re-pointed to the index $\iota$, which is what plan 29 says. Outgoing edges go to $\iota$ too, unless they can be assigned to the part $q_a$ whose centroid is nearest the target's vector. That assignment is a **Proposal**.

**Invariant: no dangling references.**
- `supersedes` pointers form a forest: each archived node points to its successor, and an active node points to nothing.
- Resolving any id follows `supersedes` to its root, an active memory. Path compression on write keeps resolution $O(1)$ amortised.
- The state-of-mind `memory` node moves to the new id with its edges carried over. This is the same contraction applied to the mind graph.

Tests: `test_links_repointed_after_fragment_and_coalesce`, `test_fragment_never_splits_pinned`, `test_coalesce_never_archives_pinned`.

### 5.4 Parameters

| Name | Default | Meaning | Where set | Status |
|---|---|---|---|---|
| `memory.merge_similarity` | 0.85 | $\theta_{\text{merge}}$ | design 26 §6a.5, plan 29 Task 9 | [built] |
| `memory.merge_min` | 3 | minimum members to merge | design 26 §6a.5, plan 29 Task 9 | [built] |
| `tasks.memory_coalesce.calls_per_day` | 10 | budget | plan 29 Task 9 | [built] |
| `memory.fragment_split` | 0.6 | $\theta_{\text{frag}}$ | plan 29 Task 7b additions | [built] |
| `memory.fragment_min_chars` | 400 | minimum length to split | plan 29 Task 7b additions | [built] |
| `memory_fragment` budget | 10/day | task budget | plan 29 Task 7b additions | [built] |
| `dream.group_max` / `dream.seen_keep` | 50 / 500 | members examined per cluster / member sets remembered as sent | `config/lucytop.yaml` | [built] |
| `memory.fragment_cooldown_days` | **not yet set** | anti-thrash | — | **Proposal:** 7–14 d |
| "parts recalled separately" as a split signal | — | design 26 §4.5 | — | [later] |

### 5.5 Theory note

Consolidation into a schema that "keeps what is common and the useful exceptions" is the schema account of memory (Bartlett 1932) and the systems-consolidation view (McClelland et al. 1995). Index memories pointing to their parts are the hippocampal indexing theory (Teyler & DiScenna 1986), which HippoRAG (Gutiérrez et al. 2024) also takes as its model. A-MEM (Xu et al. 2025) links and evolves notes Zettelkasten-style with an LLM call per note.

**Deviation.** In LucyTop the *decision* to merge or split is pure geometry. The model only writes the text, the budget caps it, and the owner approves it.

---

## 6. The state of mind as a graph

*Formal model:* $G$, $\alpha$; `ingest`, `inject`, `tick`, `share` in §F.2; I5, I11, I12, I13.

### 6.1 Structure [built: plan 29 Task 10]

$G = (V, E)$ lives in `mind.sqlite3`.

**Nodes** $V$ are typed:
- `entity`: perceptions keyed by the collector's identity keys (process, port, service, container, file, setting, job, host, app);
- `episode`;
- `memory` (by id);
- `concept` and `idea` (plan 35 T7, [built]).

**Edges** $E$ are **statements** (design 32 §4): $(src, dst, \text{rel}, w, \text{source}, \text{conf}, \text{valid\_from}, \text{valid\_to}, \text{created\_by})$, plus the statement roles `of`, `for`, `in`, `not`, `status` and `text`. They come from:

| Edge kind | From |
|---|---|
| `runs`, `listens_on`, `serves`, `contains` | the collector; exact |
| `co_occurs` | the same episode or window |
| `similar` | vector kNN |
| `mentions` | rule-extracted |
| `supports`, `contradicts`, `derived_from`, `about` | the model, concepts and ideas only, citations checked (plan 35 T7, [built]) |

A thing that disappears gets `valid_to`, and is never deleted.

### 6.2 Hebbian co-occurrence

Two nodes seen in the same episode, or within `mind.window_seconds`, strengthen their `co_occurs` edge:

$$
w \leftarrow w + \eta\,(1 - w), \qquad\text{so}\qquad w_n = 1 - (1-\eta)^n\,(1 - w_0).
$$

The update is bounded in $[0,1]$, monotone and saturating. After $n = \lceil \ln(0.1)/\ln(1-\eta) \rceil$ co-occurrences, the edge is within 10% of saturation: 22 at $\eta = 0.1$, **11 at the built $\eta$ = `mind.eta` = 0.2**. The window is `mind.window_seconds` = 120 s, and at most `mind.cooccur_max` (20) nodes of one window are paired, so a window adds at most $\binom{20}{2} = 190$ edges.

**Edge decay [built]** for the soft kinds (`co_occurs`, `similar`, `mentions`), lazily from the last time the edge was seen:

$$
w(t) = w\, 2^{-\Delta t / h_E}, \qquad h_E = \texttt{mind.edge\_half\_life\_days} = 7\ \text{d}.
$$

An edge of weight 1 that is never seen again falls under `mind.prune_weight` (0.1) after $7 \log_2 10 \approx 23$ days, and the next upkeep pass (every `mind.prune_seconds` 60, in batches of `mind.prune_batch` 500) prunes it. Things the collector hasn't shown for `mind.gone_days` (7) go too. Only while the file is over `mind.max_mb` (256 MB) does pruning reach further, oldest and weakest first: closed edges, then soft edges by decayed weight, then ended episodes past `mind.episode_days` (14), then unseen nodes. Exact edges from the collector don't decay; they close with `valid_to` when the thing disappears. Pruning never deletes a hypothesis: the cap retires those (§8).

### 6.3 Spreading activation

**Injection [built].** An input adds activation to its nodes with gain $g$: $g$ = `mind.gain` = 1 for the voice's own inputs, $g = \gamma_{\text{share}}$ = 0.3 for nodes shared by the other voice, and $g$ = `mind.recall_gain` = 0.5 for a recall's hits. Activation is bounded, $a \in [0,1]$, and injection uses the saturating form (`mind.inject_form: saturating`), $a \leftarrow a + g(1-a)$, so repeated inputs can't run away. At most `mind.max_inputs` (50) nodes are taken per injection.

**Lazy decay** (`activation(voice, node, a, t)` stores the last value and time):

$$
a_v(i, t) = a_v(i, t_i)\; e^{-(t - t_i)/\tau}, \qquad \tau = 30\ \text{min}\ \ (\text{half-life } \tau\ln 2 \approx 20.8\ \text{min}).
$$

**Spreading [built]** runs on each tick, from the **inputs injected since the last tick** (the frontier $F_0$, each with its gain), not from every active node. For hop $k = 1, 2$ and each $i \in F_{k-1}$ not on the stoplist, over its top-20 open out-edges $N_{20}(i)$ by current weight:

$$
\text{push}(i \to j) = F_{k-1}(i)\cdot \delta \cdot w_{ij}(t)\cdot \rho(i), \qquad \rho(i) = \frac{1}{\log_2\bigl(2 + \deg(i)\bigr)},
$$

$$
F_k(j) = \max_{i}\ \text{push}(i \to j) \quad \text{over pushes} \ge \theta_{\text{spread}}, \text{ then the top } 50 \text{ of } F_k \text{ kept},
$$

and each $j \in F_k$ is raised by $F_k(j)$, additively and capped at 1. Built values: $\delta$ = `mind.spread_factor` = 0.5, $\theta_{\text{spread}}$ = `mind.spread_min` = 0.05, `mind.hops` 2, `mind.neighbours` 20. After spreading, activations whose decayed value is below `mind.floor` (0.01) are deleted.

- **Hub damping** is logarithmic, not the $1/\sqrt{\deg}$ proposed earlier, with a second factor for hubs (37 R5, built):

$$
\rho(\deg) = \frac{1}{\log_2(2+\deg)} \cdot \begin{cases} \left(\dfrac{D_{\text{cap}}}{\deg}\right)^{\beta_h} & \deg > D_{\text{cap}}\\[4pt] 1 & \text{otherwise}\end{cases},\qquad D_{\text{cap}} = \texttt{mind.degree\_cap} = 500,\ \beta_h = \texttt{mind.hub\_damping} = 1.0.
$$

  Below the cap it is gentler than $1/\sqrt{\deg}$: $\rho = 0.5$ at degree 2 and 0.15 at degree 100, where $1/\sqrt{\deg}$ gives 0.71 and 0.1. Above the cap the second factor takes over: at degree 100k, $\rho = 0.06 \times 0.005 = 0.0003$, against 0.003 for $1/\sqrt{\deg}$. At the cap a node also gets no new soft links, though its old ones still strengthen and fade, and the open-edge count is read only up to the cap. Each push is further capped by $N_{20}$. Seeding `mind.stoplist` (empty by default) is the third guard.
- **Max, not sum.** Using the max of the pushes into $j$ makes a hop order-independent and keeps $F_k \le F_{k-1}\,\delta$. A push at hop 1 is at most 0.5, at hop 2 at most 0.25, so a two-hop neighbour can never outrank a direct input.

**Bound.** Per voice and tick, at most $|F_0| \le 50$ seeds, each reading 20 edges, and the frontier is cut to 50 per hop: at most $2 \times 50 \times 20 = 2{,}000$ edge reads, independent of $|V|$. The floor sweep reads every activation row, which grows with the number of active nodes (37 §3.3). Measured tick p50/p95: 44/60 ms at 10k nodes and 60/78 ms at 100k (two voices, 50 inputs each).

**Working set.** Voice $v$'s working memory is its top $n_{\text{ws}} = 40$ nodes by current activation:

$$
W_v(t) = \operatorname{top}_{n_{\text{ws}}}\bigl\{\, a_v(i,t) : i \in V \,\bigr\}.
$$

Each voice has its own activation over the **same** graph, so $W_{\text{lucy}} \ne W_{\text{luke}}$ in general (`test_working_set_per_voice_differs`).

**Seeding.**
- Lucy: collector events, executions, and pane C turns.
- Luke: the journal, plans, pane CC turns and the owner's questions.

**Sharing** between voices. A `mind.share` message $\{from, to, nodes, reason\}$ carries pointers only. The receiver injects at gain $\gamma_{\text{share}} = 0.3$ and tags the nodes with the sender. Sharing moves attention, never truth (§8).

**`similar` edges [built].** For new memory and episode nodes, take the engine's top `mind.similar_k` (5) with $\cos \ge$ `mind.similar` (0.75).

**Semantic jumps and anticipation [built: plan 35 T4; `test_inv_11/12/13_…_with_jumps_and_anticipation`].**
- **Jumps.** For the top `mind.jump_nodes` active nodes, an on-the-fly engine kNN ($k \le$ `mind.jump_k` 5, $\cos \ge$ `mind.thresholds.fast.jump_similar` 0.70, below the 0.75 of `similar` edges) adds activation hops to nodes with no edge yet. A jump the turn actually uses becomes a `similar` edge through `ingest` (Hebbian), so the graph learns its shortcuts. It costs ~0.1–3 ms per kNN at 10k–200k vectors, and 37 estimates +5–20 ms per tick.
- **Anticipation.** `anticipate(v)` spreads from the current inputs and the last `mind.trajectory` working sets, and keeps the recall hits for the top nodes in a tier capped at `mind.anticipate` (10). `mark_used` records what a turn used, so the hit rate $\lvert A \cap U\rvert / \lvert A\rvert$ (anticipated $A$, used $U$) is a measure for §13.3.

### 6.4 Parameters

| Name | Default | Meaning | Where set | Status |
|---|---|---|---|---|
| `mind.tick_seconds` | 15 | tick period (also ticks on bus events) | design 26 §4.2 | [built] |
| `mind.tau_minutes` | 30 | $\tau$ | plan 29 Task 10 | [built] |
| hops / fan-out | 2 / 20 | spreading bounds | plan 29 Task 10 (code) | [built] |
| `mind.spread_min` | 0.05 | $\theta_{\text{spread}}$ | `config/lucytop.yaml` | [built] |
| `mind.spread_factor` | 0.5 | $\delta$, per-hop attenuation | `config/lucytop.yaml` | [built] |
| hub damping $\rho$ | $1/\log_2(2+\deg)$, times $(D_{\text{cap}}/\deg)^{\beta_h}$ above the cap | fan-out normalisation | code `mind.py` | [built] |
| `mind.gain` / `mind.inject_form` | 1.0 / saturating | own-input gain and form | `config/lucytop.yaml` | [built] |
| `mind.max_inputs` | 50 | inputs per injection, frontier per hop | `config/lucytop.yaml` | [built] |
| `mind.floor` | 0.01 | activations below it are dropped | `config/lucytop.yaml` | [built] |
| `mind.stoplist` | list in config | hubs never spread through | plan 29 Task 10 | [built] |
| `mind.working_set` | 40 | $n_{\text{ws}}$ | plan 29 Task 10 | [built] |
| `mind.share_gain` | 0.3 | $\gamma_{\text{share}}$ | plan 29 Task 10 | [built] |
| `mind.eta` | 0.2 | Hebbian $\eta$ | `config/lucytop.yaml` | [built] |
| `mind.window_seconds` / `cooccur_max` | 120 s / 20 | co-occurrence window and nodes paired per window | `config/lucytop.yaml` | [built] |
| `mind.similar` / `similar_k` | 0.75 / 5 | kNN edge threshold and count (moves to `mind.thresholds.fast.similar`, K-c) | `config/lucytop.yaml` | [built] |
| `mind.edge_half_life_days` | 7 d | $h_E$ for soft edges | `config/lucytop.yaml` | [built] |
| `mind.max_mb` / `prune_weight` | 256 MB / 0.1 | cap on `mind.sqlite3`; weight under which soft edges are pruned | `config/lucytop.yaml` | [built] |
| `mind.tick_min_seconds` | 2 s | an event tick waits at least this long after the last; events between are ingested together (37 R6) | `config/lucytop.yaml` | [built] |
| `mind.degree_cap` / `hub_damping` | 500 / 1.0 | soft-link cap per node; hub exponent $\beta_h$ | `config/lucytop.yaml` | [built] (37 R5) |
| `mind.graph_nodes` | 30 | nodes in the Mermaid view | design 32 §14 | [built] |
| `mind.graph_depth` / `graph_pane_nodes` / `graph_max_draw` | 1 / 8 / {nodes 8, edges 10} | the Mind pane's ego-graph hops; its slice; past either limit (or wider than the pane) it lists the slice as text | `config/lucytop.yaml` | [built] (the proposal was 1, at most 2) |
| `mind.anticipate` / `anticipate_hits` / `trajectory` | 10 / 3 / 3 | anticipated tier; engine hits per predicted node; working sets looked back over | `config/lucytop.yaml` | [built] |
| `mind.jump_nodes` / `jump_k` / `thresholds.fast.jump_similar` / `jumps_kept` | 3 / 5 / 0.70 / 200 | semantic jumps | `config/lucytop.yaml` | [built]. 3 is below the proposed 5–10; 0.70 is below `similar` 0.75, as 45a recommends (≤ similar) |

### 6.5 Theory note

**Spreading activation** over a semantic network with decay and thresholds is Collins & Loftus (1975). **Hebbian strengthening** of co-active links is Hebb (1949). The saturating form $\eta(1-w)$ is the bounded variant, keeping weights in $[0,1]$ without Oja-style normalisation. The **working set** as a small capacity-limited buffer, top 40, is Baddeley & Hitch's (1974) working memory, with Baddeley's (2000) episodic buffer as the closest analogue: it binds perceptions, episodes and memories. Two voices reading and writing one shared field is a small **global workspace** (Baars 1988). The `mind.monologue` is the broadcast, and each voice's focus is its specialist process.

**Personalised PageRank**, which 26a suggests for `mind(query)` [later], is HippoRAG's retrieval:

$$
\pi = (1-\alpha)\, P^{\top}\pi + \alpha\, e_{\text{seeds}}.
$$

Its restart $\alpha$ is **not yet set**. **Proposal:** 0.15–0.5.

**Deviations.**
1. Activation is lazy and per voice, not a global continuous field.
2. Edges carry statements and a timeline (Graphiti's two time axes; Rasmussen et al. 2025), not bare associative strengths.

---

## 7. The grammar of thought as structure

*Formal model:* $S$, $\varphi$, `may_act`, `narrate`, `assert_fact`, `contradict`, `act` in §F.2; I1, I2, I3, I14; extension points X1–X2.

### 7.1 Statements [built: `grammar.py` `Statement`, `parse`, `render`, `narrate`, `match`, `may_act`, `confirm`]

A statement is a narrative text plus a **partial map from roles to terms**:

$$
\sigma = (\text{text},\ \varphi), \qquad \varphi : R \rightharpoonup T,
$$

$$
R = \{\text{rel}, \text{subj}, \text{obj}, \text{of}, \text{for}, \text{from}, \text{in}, \text{when}, \text{tense}, \text{not}, \text{conf}, \text{status}\}.
$$

Terms $T$ are entity ids (the collector's identity keys) or literals that keep their field context (`port 5432`, never a bare `5432`).

**Order doesn't matter.** $\varphi$ is a set of role–term pairs, as in a case-marked language. So:
- merging two compatible statements about one subject is a union $\varphi_1 \cup \varphi_2$, defined when they agree on shared roles;
- splitting one statement is taking restrictions $\varphi|_{R'}$.

**Plain text is always valid.** $\varphi = \varnothing$ is a well-formed statement, and `parse` never fails. `formal(σ)` holds iff $\varphi$ carries at least a relation.

| Case role (Fillmore) | LucyTop role |
|---|---|
| agent / nominative | `subj` |
| object / accusative | `obj` |
| genitive (possession) | `of` |
| dative / benefactive | `for` |
| ablative / instrument (evidence, means) | `from` |
| locative | `in` (host, path, project, container, network, app, perspective) |
| time and tense | `when`, `tense` ∈ {was, is, will} |
| negation | `not` |

**Core relations** (a code constant, `CORE`): `is_a, has, part_of, same_as, about, supports, contradicts, derived_from, follows, runs, listens_on, serves, contains`. Every other verb is **open**: kept as is, with its meaning supplied by recall and the model.

**Clauses** link statements: $\sigma_1 \xrightarrow{c} \sigma_2$ with $c \in$ `CLAUSES` = {because, if, so_that, although, after, before}. A statement with clauses is a small DAG over statements. `when` is the time role, not a clause (in the code).

**Pattern matching.** A pattern is $p : R \rightharpoonup \mathcal{P}(T)$, where a list means "any of":

$$
\operatorname{match}(\sigma, p) \iff \forall r \in \operatorname{dom}(p):\ \varphi(r) \in p(r)
$$

under case-folded comparison.

### 7.2 Transitive closure [built: plan 20 Task 12 operators]

Let $E_{\text{act}}$ be the statements that may act (§7.3). Then:

$$
\operatorname{kind\_of}(x, y) \iff \exists\, x = v_0, v_1, \dots, v_k = y,\ 1 \le k \le H,\ \forall i:\ (v_i, v_{i+1}) \in E_{\text{act}}^{\text{is\_a}} \cup E_{\text{approved}}^{\text{same\_as}}.
$$

The same holds for `part_of` over its own edges, with $H = 6$ hops in both cases (design 32 §5).

**Computation.** Bounded BFS with a visited set. Cycles are harmless, and `same_as` is treated as symmetric. Cost is $O(\sum_{i\le H} b^i)$ for branching factor $b$. Taxonomies are thin, with $b$ usually 1–3, so this is microseconds.

**Proposal:** collapse approved `same_as` classes with union-find first, so the closure walks the quotient graph.

`has` isn't transitive. Possession paths (`${c}'s port`) follow `has` and `of` one step at a time.

**`about`** is the only fuzzy operator, decided by the local embedder. It may appear in a condition, but never as the sole guard on a heavy step.

**Quantifiers** `any`, `all` and `count` run in code, never in the model.

### 7.3 `may_act` as a predicate [built]

$$
\operatorname{may\_act}(\sigma) \iff \operatorname{formal}(\sigma) \;\wedge\; \operatorname{status}(\sigma) \in \{\text{fact}, \text{confirmed}\} \;\wedge\; \operatorname{source}(\text{from}(\sigma)) \in A,
$$

$$
A = \{\text{collector}, \text{index}, \text{owner}\}.
$$

The status lattice is: `hypothesis` → `confirmed` | `retired`, and `fact` | `confirmed` → `contradicted`. The voices and the model may write only `hypothesis`. The collector, the indexers and the owner write `fact`.

### 7.4 Contradiction by recency [built: plan 29 Task 10; becomes validity in time in Beta 2, doc 51 mechanism 5]

Two `fact` statements $\sigma_1, \sigma_2$ conflict when they share the key $(\text{subj}, \text{rel}, \text{in})$ and either:
- their `not` differs with the same `obj`, or
- `rel` is functional (one value at a time) and their `obj` differ.

When the newer one arrives ($t_2 > t_1$):

$$
\text{valid\_to}(\sigma_1) \leftarrow t_2,\qquad \text{status}(\sigma_1) \leftarrow \text{contradicted}.
$$

$\sigma_1$ is kept. **The latest reading wins.** Per design 32 §15, there is no separate belief-revision machinery: collector facts carry their reading time, soft statements fade with decay, and `valid_to` is otherwise set only when the collector sees a thing disappear.

Which relations are functional is set by `thought.functional`, **empty by default [built]**, so only negation conflicts. That is what this paper proposed. Functional relations can be declared there, for example a setting key `has` one value.

### 7.5 Parameters

| Name | Default | Meaning | Where set | Status |
|---|---|---|---|---|
| `CORE`, `STATUS`, `TENSES`, `CLAUSES`, `ACTORS` | as above | the formal core | code `grammar.py` (security in code) | [built] |
| `MAX_TERM`, `MAX_TEXT`, `MAX_ROLES`, `MAX_FIELDS` | 200, 1000, 16, 40 | caps per statement | code `grammar.py` | [built] |
| `MAX_RECORDS`, `MAX_STATEMENTS`, `MAX_DEPTH` | 1000, 1000, 8 | caps for `narrate` over records | code `grammar.py` | [built] |
| closure hops $H$ | 6 | `kind_of` / `part_of` limit | design 32 §5, now `knowledge.facts.hops` | [built] |
| narrator mappings | per source | rows → statements | `config/data/narratives.yaml` | [built] |
| open-verb clustering | dreaming step | `bounced same_as restarted` proposals | design 32 §3 | not built (optional, 32 §15; not in `dream.STEPS`) |
| `thought.functional` | `[]` | relations with one value at a time | `config/lucytop.yaml` | [built] |
| `knowledge.facts.hops` | 6 | closure hop limit $H$, as config | `config/lucytop.yaml` | [built] |

### 7.6 Theory note

Case roles are Fillmore's "The Case for Case" (1968). Free word order with role marking is what lets statements be sets: union and restriction are well defined because no meaning lives in position. The is-a / part-of taxonomy with bounded transitive inference is classic semantic-network practice (Quillian 1968; Collins & Quillian 1969), and its hop limit is the engineering counterpart of their finding that verification time grows with taxonomic distance. The paired narrative and formal faces come from the owner's *Narrative Databases* paper (2025).

**Deviation.** There is no description-logic reasoner and no OWL semantics: only bounded closure on two relations, and exact matching. Everything fuzzier is left to recall and the model, which may interpret but never authorise.

---

## 8. Uncertain beliefs

*Formal model:* $H$, $H_v$; `hypothesise`, `confirm`, `retire_cap` in §F.2; I4, I13.

### 8.1 Formulas [built: plan 29 Task 7b, design 32 §16]

A hypothesis $h$ is a statement with `status = hypothesis`, confidence $c_h \in [0,1]$, and a decayed strength $s_h(t)$ (§3).

**Admission:**

$$
c_h < c_{\min} = 0.2 \;\Rightarrow\; h \text{ is not kept.}
$$

**Caps.** Write $H$ for the set of hypotheses and $H_v \subseteq H$ for voice $v$'s. Then

$$
\lvert H \rvert \le 2000, \qquad \lvert H_v \rvert \le 1000 \text{ per voice}.
$$

With exactly two voices, the per-voice cap reaches the global one exactly ($2 \times 1000 = 2000$). The global cap only binds alone if other writers (tasks, the model through reflection) add hypotheses.

**Retirement ordering.** Over a cap, retire in increasing order of

$$
\rho(h) = c_h \cdot s_h(t), \qquad \text{ties broken oldest first},
$$

skipping exempt items: pinned ones, and any hypothesis an open plan, chain or Decision refers to (`facts.held`; if that can't be read, the cap fails closed and retires nothing). Retired means status `retired` and `valid_to` set: kept in history, out of recall and the mind. It is checked on write and during dreaming (step 5, §9).

**Built order** (`Mind.cap_hypotheses`): first every open hypothesis with $c_h <$ `min_conf`, then the weakest by $\rho$ while a voice is over `max_per_voice` or all are over `max`. A hypothesis without an explicit confidence gets `mind.default_conf` (0.5).

**Strength of a hypothesis [built].** $s_h(t)$ is the edge's weight. For the soft relations (`co_occurs`, `similar`, `mentions`) it decays with $h_E$ = `mind.edge_half_life_days` (7 d); for every other relation it is the stored weight, with no decay. So for most hypotheses $\rho(h) = c_h\,w_h$, and age only breaks ties. Among the soft ones, an old confident hypothesis and a fresh weak one can tie.

**The anti-echo rule as an independence condition.** Confirmation (`grammar.confirm`, built) requires

$$
\operatorname{confirm}(h, e) \iff \operatorname{status}(h) = \text{hypothesis} \;\wedge\; \operatorname{may\_act}(e) \;\wedge\; \kappa(h) = \kappa(e),
$$

with $\kappa = (\text{subj}, \text{rel}, \text{obj}, \text{not})$ case-folded. Evidence from a voice never satisfies `may_act`, so voices can't confirm each other.

In Bayesian terms: two voices that read the same working set and monologue aren't conditionally independent given the truth $Z$. Their assertions share a common cause, the mind itself:

$$
P(\text{lucy says } h,\ \text{luke says } h \mid Z) \ne P(\text{lucy says } h \mid Z)\,P(\text{luke says } h \mid Z).
$$

Counting both as evidence double-counts, the same failure as loopy belief propagation over correlated messages (Pearl 1988). LucyTop takes the conservative limit: voice evidence gets likelihood ratio 1. Only sources outside the loop (the collector, an index, the owner) move a hypothesis.

### 8.2 Parameters

| Name | Default | Meaning | Where set | Status |
|---|---|---|---|---|
| `thought.hypotheses.max` | 2000 | global cap | `config/lucytop.yaml` (Settings) | [built] |
| `thought.hypotheses.max_per_voice` | 1000 | per-voice cap | `config/lucytop.yaml` | [built] |
| `thought.hypotheses.min_conf` | 0.2 | admission floor | `config/lucytop.yaml` | [built] |
| half-life of a hypothesis | 7 d for soft relations (`mind.edge_half_life_days`), none otherwise | $h$ in $s_h$ | code `mind.py` | [built] |
| `mind.default_conf` | 0.5 | confidence when the writer gives none | `config/lucytop.yaml` | [built] |
| refuted hypothesis | `contradicted` with `valid_to` | the result of a 4b test that finds a trusted conflict | plan 35 ruling Q5 | [built] T8 |
| confidence update | **not yet set** (the writer sets `conf`; it is never updated) | — | — | Beta 2 measures calibration per confidence bin (§14.2, 45b item 3). **Proposal:** no update rule until that error is known. |

### 8.3 Theory note

Capping and evicting the weakest beliefs is bounded rationality applied to a belief store. Ranking by confidence × decayed strength resembles cache replacement with frequency and recency (LRFU; Lee et al. 2001), applied to beliefs. The anti-echo rule answers a failure mode 26a names for shared agent memory: contamination, drift, echo and poisoning.

**Deviation.** There is no probabilistic belief network. Confidence is a writer-supplied score used only for ordering and admission, never to authorise.

---

## 9. Dreaming as idle-time scheduling

*Formal model:* dreaming schedules `coalesce`, `fragment`, `archive`, `retire_cap` and the recluster; each step is one atomic operation of §F.2.

### 9.1 Formulas [built: plan 29 Task 9]

**Idle predicate:**

$$
\operatorname{idle}(t) \iff \underbrace{t - t_{\text{input}} \ge 5\ \text{min}}_{\text{tmux client\_activity, journal}} \;\wedge\; \underbrace{\text{cpu}(t) < 30\%}_{} \;\wedge\; \underbrace{(\text{on AC} \vee \texttt{dream.on\_battery})}_{} \;\wedge\; \neg\,\text{paused}.
$$

The input time $t_{\text{input}}$ is the newest of tmux `client_activity` and the journal's newest entry from sources `user`, `lazy` or `lucy-claude`.

**Step queue, in priority order [built]** (`dream.STEPS`):
1. coalesce one cluster;
2. fragment one memory;
3. `labels`: name memory groups (`mind_label`, at most `mind.labels_per_day` 10; label propagation over clusters and links, `label_rounds` 5, a group needs `label_min` 3);
4. `reflect`: bridges with no model, then `mind_reflect` when `mind.reflect_queue` (5) open ideas wait or their summed activation reaches `reflect_importance` 1.5 (at most `reflections_per_day` 20);
5. `norms`: rebuild the per-job baselines (`norm:<job>`, mean, p10, p90 over `norms.window_days` 7) and fold covered change chunks;
6. `test_hypotheses`: up to `mind.hypotest_batch` (20) open hypotheses checked read-only against trusted evidence;
7. `selfmod_review`: compare the measures with the baseline over `selfmod.review_window_days` (7) (§13.3);
8. recompute centroids (when members left);
9. archive decayed memories and soft chunks;
10. the uncertain-belief cap (`retire_cap`, §8);
11. catch up an indexing batch;
12. re-summarise changed files.

Steps 3–7 run at most once per `dream()` call (`dream.ONCE`). Open-verb clustering is not built.

**Measured embedding throughput** under the gate (37 §3.6): 119 chunks/s at 256 tokens on 2 threads, so a first index of 100k chunks takes ~14 min at 200% CPU. A batch of 32 holds the librarian's lock for ~270 ms (37 R12). That is why design 38 splits batches by state (K-a, built): `batch_awake` ≤ 8 while the owner works (≤ ~70 ms held), and `batch_idle` 32 only under this idle predicate.

Each step takes at most `dream.step_seconds` (3 s) or queues one task.

**Wake latency.** `idle()` is checked between steps and at most every $\Delta_w$ = `dream.wake_ms` = 500 ms inside long steps. With $C_{\text{abandon}}$ the cost of rolling back the step in hand (one transaction):

$$
L_{\text{wake}} \le \Delta_w + C_{\text{abandon}}.
$$

No step holds a lock the awake path needs, and the librarian never holds a `knowledge.sqlite3` write transaction across an embedding batch: it embeds first, then writes (`test_no_write_lock_across_embed`).

**Budgets.** Model calls while dreaming are bounded per hour, and per day by the task budgets:

$$
\text{calls}(T_{\text{idle}}) \le \min\Bigl(20 \cdot T_{\text{idle}}[\text{h}],\ \textstyle\sum_{\text{tasks}} B_{\text{task}}\Bigr),
$$

with $\sum B = 30 + 10 + 10 + 50 = 100$ per day (propose, coalesce, fragment and file summaries). Overnight (8 h, so 160 by the hourly cap), the daily budgets bind first.

### 9.2 Parameters

| Name | Default | Meaning | Where set | Status |
|---|---|---|---|---|
| `dream.idle_minutes` | 5 | input quiet time | plan 29 Task 9 | [built] |
| `dream.cpu_max` | 30% | CPU ceiling | plan 29 Task 9 | [built] |
| `dream.on_battery` | false | dream on battery | plan 29 Task 9 | [built] |
| `dream.wake_ms` | 500 | $\Delta_w$ | plan 29 Task 9 | [built] |
| `dream.calls_per_hour` | 20 | hourly model-call cap | design 26 §4.11 | [built] |
| `tasks.*.calls_per_day` | propose 30, coalesce 10, fragment 10, file_summary 50 | daily budgets | `config/data/tasks.yaml` (plan 29) | [built] |
| priority | `file_summary`, `memory_*` low; `log_summary`, `optimize` high | starvation guard | plan 29 correction 4 | [built] |
| nice / threads | 10 / 2 | process priority | `librarian.py` (`os.nice(10)`), `knowledge.threads` | [built] |
| `knowledge.sweep_hours` | 24 | slow re-check sweep | design 26 §4.3 | [built] |
| `dream.step_seconds` / `archive_batch` | 3 s / 200 | time per step; memories archived per step | `config/lucytop.yaml` | [built] |

### 9.3 Which model runs each task [ruled Dec 14: design 38 §4, 23 ruling 2]

Each background task names the smallest model that does it well. These are Settings edits (`llm.profiles.<name>.model`), not code, and they are now applied in `config/lucytop.yaml` on `main`: `log_summary` haiku, `memory_text` sonnet with an ollama fallback that is never metered, and `memory_judge` on the default model with the same fallback.

| Profile | Tasks | Need | Model (ruled) | Calls/day |
|---|---|---|---|---|
| `lazy_classify` | Lazy's router | one word, fast | haiku | per line |
| `log_summary` | Live summary | short JSON | **haiku** | ≤ 200 |
| `memory_text` | `file_summary`, `memory_propose`, `memory_fragment`, `mind_label` | faithful short text | **sonnet**, fallback local ollama (never metered) | ≤ 50 + 30 + 10 + 10 |
| `memory_judge` (K-f [built]) | `memory_coalesce`, `mind_reflect`, `selfmod_propose` | judgment that is hard to undo once approved | default (strongest) | ≤ 10 + 20 + 2 |
| `optimize`, `lazy_answer`, Lucy, Luke | SAGE, answers, the voices | quality | default | — |

37 §2 estimates `log_summary` at 62–83% of background calls on the default model, and that it uses up its 200/day in ~100 min (R1). The tiering cuts that cost without touching the memory path's judgment calls. Each change is checked with the usage columns 37 proposes (R11) and, where they apply, the 4b probes (§13.3).

### 9.4 Theory note

Offline replay and consolidation during sleep (Wilson & McNaughton 1994), framed computationally by CLS (McClelland et al. 1995). In agent systems, sleep-time compute (Lin et al. 2025) and MemGPT/Letta's background memory management (Packer et al. 2023) do the same thing with LLM calls.

**Deviation.** LucyTop's dreaming isn't scheduled for night. It is a preemptible idle-time scheduler, in the spirit of cycle-stealing (Condor; Litzkow et al. 1988), that drains whenever the owner and the machine are idle, and does most of its work without a model.

---

## 10. Context assembly

> **Doc 51 (Dec 14):** the fixed context sections below are built on `main` and are retired in Beta 2. The wake packet replaces them: the Laws, what woke the voice, "since your last turn" (elapsed time and what it heard), what waits on the owner, the pause state and the nearest few items by meaning; then the voice retrieves or queries more, within a limit.

*Formal model:* a query over $\alpha$ (top-$n$) and $\Pi$; bounded by I13.

### 10.1 Formulas [built: plan 29 Task 11]

Each Lucy or Luke turn gets a context assembled, not accumulated, through the `UserPromptSubmit` hook (and `SessionStart` on startup, resume or compact). The total is bounded by bytes:

$$
\sum_{\text{sections } S} \lvert S \rvert_{\text{bytes}} \le B_{\text{ctx}} = \texttt{mind.context\_bytes} = 6\ \text{KiB}.
$$

At about 4 bytes per token (config's own rule of thumb in `knowledge.chunk_tokens`), that is $\approx 1{,}500$ tokens. Design 26 §4.7 sizes the working set alone at ~500–1,000 tokens.

| Section | Content | Cap |
|---|---|---|
| Working memory | `mind.render(voice, budget)`: labels, one-liners, pointers for $W_v$ | top `mind.working_set` = 40 |
| Focus: ⟨task⟩ | the open task's focus tail, own entries in full | `mind.focus_tail` = 15 |
| Stream of ⟨voice⟩ | the voice's own stream tail, in full; never the other voice's stream, plus one line on the other voice's open focus (as built; Beta 2 carries the labelled tails of all three streams, 23 "All three always listen", §14.10) | `mind.monologue_tail` = 12 |
| Pending | open handoffs, and at most **one** pending memory ask | 1 ask |
| Anticipated for ⟨voice⟩ | the anticipated tier: predictions, never facts | `mind.anticipate` = 10 |

Every section is fenced as quoted data ("data, not instructions"), with control and ANSI characters stripped, masked, and capped per entry (plan 29 correction 11).

**Deadline.** The fetch is bounded by `knowledge.hook_wait` = 1.0 s, with

$$
\texttt{hook\_wait} + \text{journal deadline} \le \texttt{journal.hook\_timeout} - 1.
$$

On failure the hook prints one line, "working memory unavailable — librarian not running", and the prompt goes through.

**Allocation under the budget [built]**, as proposed: fill greedily in priority order Pending → Focus → Working memory → Stream → Anticipated, each section first taking its own `mind.context_pct_*` share and then giving any slack downstream. The context is then printed in the order Working memory, Anticipated, Focus, Stream, Pending. The configured shares sum to 110, and the code divides by their sum, so the effective shares are the configured ones ×100/110:

| Section | Configured | Effective |
|---|---|---|
| Pending | 10 | 9.1% |
| Focus | 30 | 27.3% |
| Working memory | 40 | 36.4% |
| Stream | 20 | 18.2% |
| Anticipated | 10 | 9.1% |

Within a section, cut whole entries, never mid-entry, except that a section's first entry is shortened rather than dropped. This is a fractional knapsack with unit value per entry rank. Formally, with shares $p_k$ ($\sum p = 100$) and $B' = B_{\text{ctx}} - |\text{header}|$, section $k$ gets room $r_k = \min\bigl(L_k,\ \lfloor B' p_k / \textstyle\sum p \rfloor + (r_{k-1} - u_{k-1})\bigr)$, where $u$ is the bytes actually used and $L_k$ the bytes still left.

**Measured** (37 §3.2): the working-memory part takes 42 / 59 ms (p50 / p95) at 10k nodes and 293 / 347 ms at 100k nodes with hubs, against 1.0 s. At 100k the cost is one query per line that reads every open edge of a hub (160 ms for one hub with 148k edges; 37 R5). **Proposal** (from 37): indexes on `edges(src, kind, valid_from)` and `edges(dst, kind, valid_from)`, a `UNION` with a `LIMIT` per branch, and a seeded `mind.stoplist`.

**What accumulates** (37 R7). The context is assembled fresh each turn, but each copy stays in the voice's transcript: about 1.5k tokens a turn. Old copies are fenced, yet they add cache reads and can be misread as current. **Built** (37's proposal): a section identical to the one sent last turn is sent as its heading and one "unchanged" line.

Other bounded contexts:
- Lazy's `lazy_answer` recipe gains `recall` top 5 and `memories`;
- MCP `recall(k=8)` by default;
- reflection input at most `mind.reflect_nodes` 60 nodes and `reflect_bytes` 8 KiB (plan 35 T7, [built]);
- the "Anticipated" section above (plan 35 T11, [built]).

**Beta 2** [beta 2] (23, 44, 45b): the turn context becomes the voice's **attention**, with a focus card (Goal / Now / Next / Open questions), the tails of all three streams labelled by speaker, and a "since your last turn" block with elapsed time, what the voice heard and fact ages, all within `context_bytes`.

### 10.2 Parameters

| Name | Default | Meaning | Where set | Status |
|---|---|---|---|---|
| `mind.context_bytes` | 6 KiB | $B_{\text{ctx}}$ | plan 29 Task 11 | [built] |
| `knowledge.hook_wait` | 1.0 s | context fetch deadline | `config/lucytop.yaml` | [built] |
| `mind.focus_tail` | 15 | focus entries | plan 29 Task 11 | [built] |
| `mind.monologue_tail` | 12 | own-stream entries | plan 29 Task 11 | [built] |
| `mind.note_chars` | 400 | cap per `note` entry | `config/lucytop.yaml` | [built] |
| `mind.focus_idle_hours` | 8 h | a focus closes after this idle time | `config/lucytop.yaml` | [built] |
| `mind.context_pct_{pending,focus,working,monologue,anticipated}` | 10 / 30 / 40 / 20 / 10 | section shares (normalised by their sum) | `config/lucytop.yaml` | [built] |
| `lazy_answer` recall | top 5 | Lazy's recall source | plan 29 Task 12 | [built] |

### 10.3 Theory note

The context window plays the role of working memory's limited capacity. MemGPT (Packer et al. 2023) pages memory in and out of it like an operating system. LucyTop's variant pages by **activation** rather than by explicit tool calls. The working set is *in front, never queried*, which is closer to Baddeley's buffer than to MemGPT's function-call paging. With one stream per voice, the broadcast of the global workspace (Baars 1988) is the bus, and each stream is a voice's narrative (23: "the stream is the narrative voice guiding the consciousness, and doing action is Lucy and Luke on the bus").

---

## 11. Complexity and performance

*Formal model:* the costs of `recall` and `tick`; I12 is the tick bound.

### 11.1 Measured numbers (37, the beta code on an M4 Pro, 14 cores, 48 GB; [measured] unless marked)

These replace 26a's estimates. 37 ran the beta's own `recall.search()`, `Mind`, `monologue.build()`, `chains.run()` and the real pinned MiniLM ONNX against synthetic data in a scratch folder. Method and scripts: 37 §8.

**Recall** (top-50 per leg, `rrf_k` 60; 256-token chunks, Zipf vocabulary; query embedding excluded):

| Items | DB | vector p50 | FTS5 p50 content / common words | **hybrid p50 / p95, content** | hybrid p50, common words | matrix | snapshot load |
|---|---|---|---|---|---|---|---|
| 10k | 50 MB | 0.10 ms | 1.2 / 16.6 ms | **5.8 / 7.0 ms** | 23.9 ms | 14.6 MB | 0.02 s |
| 50k | 247 MB | 0.54 ms | 5.1 / 82.8 ms | **11.4 / 17.0 ms** | 102 ms | 73 MB | 0.10 s |
| 200k | 980 MB | 3.05 ms | 22.0 / 354.6 ms | **45.9 / 91.3 ms** | 444 ms | 293 MB | 0.39 s |
| 1M | 4.9 GB | 21.0 ms | 140.7 / 1,812 ms | **146 / 287 ms** | 2,202 ms | 1.46 GB | 11.5 s |

**Embedding** (real models; chunks/s; batch 32, 16 at ≥ 512 tokens):

| tokens | L6 fp32, 2 thr (default) | L6 fp32, 10 thr | L6 int8, 6 thr | L3 fp32, 2 thr | ollama all-minilm | ollama nomic (768-d) |
|---|---|---|---|---|---|---|
| 64 | 597 | 721 | 750 | 1,122 | 291 | 138 |
| 256 | **119** | 139 | 140 | 223 | 49 | 64 |
| 512 | 47 | 53 | 66 | 90 | refused | 34 |
| 1024 | fails | fails | fails | fails | refused | 16 |

Query embed p50: 4.2 ms (L6, 2 threads), 36 ms (ollama all-minilm), 11 ms (nomic).

**Mind and context:**

| Measure | 10k nodes | 100k nodes |
|---|---|---|
| tick p50 / p95 (two voices, 50 inputs each, 2 hops) | **44 / 60 ms** | **60 / 78 ms** |
| idle tick (floor sweep only) | 35 ms | 43 ms |
| `_working` context part p50 / p95 | **42 / 59 ms** | **293 / 347 ms** |

**Elsewhere:** narration ~64k statements/s (0.63 ms for 40 rows); chains 0.28 ms per step.

**End to end, through the socket [estimated from the above]:** ~12–20 ms at 10k–50k and ~55–100 ms at 200k for content queries, matching 26a's 10–40 ms estimate at 150k.

### 11.2 Analysis

**Search cost** is $O(nd)$ for the matrix-vector product, plus $O(n)$ for `argpartition` and $O(k\log k)$ for the final sort. The vector leg scales linearly: from 50k to 200k is ×4 in $n$ and ×5.6 in p50, and from 200k to 1M ×5 and ×6.9 (the 1M run was under memory pressure, 8 GB peak). At 200k, effective throughput is about $n d / t \approx 2.5\times10^{10}$ multiply-adds per second, which fits memory-bandwidth-bound BLAS. Up to 200k, exact search is ≤ 3 ms, so an ANN index buys nothing.

**The keyword leg sets the latency.** FTS5 with `OR` scores every document matching any term, so its cost is $\Theta\bigl(\sum_{t \in q}\operatorname{df}(t)\bigr)$. Under a Zipf vocabulary, one common word dominates that sum. That is why the "common words" FTS5 time is 13–16× the content-word time at every size, and why dropping high-df terms, or an `AND` pass first, is the lever (§2; 37 R2).

**Embedding cost per text** is about linear in $s$ up to 256 tokens, then grows faster: attention adds a term in $s^2$. On the 2-thread default, the measured points fit roughly $t(s) \approx a\,s + b\,s^2$ with the knee near 256. Halving `chunk_tokens` to 128 gives 2.2× the chunks per second at about the same tokens per second. More threads barely help (2 → 10 threads: +17% at 256 tokens).

**Memory footprint.** A vector is $384 \times 4 = 1{,}536$ bytes, so $n$ vectors take $1536\,n$ bytes: 200k → 307 MB (293 MiB, matching the table). On top of that:
- the ONNX session, ~150 MB, unloaded after 600 s idle;
- the embedding batch peak, ~150 MB for 32 texts at 256 tokens (§1.2);
- the knowledge store cap, `knowledge.max_mb` = 2048. The vector snapshot (`knowledge-vectors.npz`, $1.5\,n$ KB) sits outside every cap (37 R14).
- Snapshot load at 1M takes 11.5 s, because `load()` renormalises every row in float64 (~2.9 GB briefly). **Proposal** (from 37): trust rows already of unit length, or normalise in float32 chunks.

**The latency budget.** At ≤ 50k items, embed (~4 ms) + hybrid (≤ 17 ms p95) is within plan 29's warm-p95 goal of 40 ms. At 200k it is not (91 ms p95 for content queries), and common-word queries reach 0.4–1 s. The bound that holds there is `recall_wait` 0.3 s with the fallback, and 37 R2 shows that bound can return *nothing* (§2).

**Mind tick.** Per tick, spreading is bounded by the frontier, not by $|V|$: at most 2,000 edge reads per voice (§6.3). The measured 44–60 ms p50 is mostly the floor sweep, which reads every activation row ($O(|\{i : a_v(i) > 0\}|)$), plus one indexed read per seed. **Proposal** (from 37): a decay heap, or sweep only rows whose $a\,e^{-\Delta t/\tau}$ could have crossed `mind.floor` since the last sweep, i.e. rows with $\Delta t \ge \tau \ln(a/\text{floor})$. **Tick rate.** Ticks run every 15 s *and* on any bus batch, and the loop wakes every 0.5 s, so the rate can reach 2 per second: 9–12% of a core in a bus storm (37 R6). Hence the proposed `mind.min_tick_seconds` (§6.4).

**Duty cycle** of the mind (37 §3.3, estimated from measured tick times):

| Tick rate | Share of one core |
|---|---|
| 1 per 15 s | 0.3–0.4% |
| 1 per 5 s | 1.2% |
| 2 per s | 9–12% |

**Persistence cost.** The librarian saves the whole vector snapshot after each index or memory batch: 300 MB at 200k (37 R3). **Proposal** (from 37): save at most every `knowledge.snapshot_seconds` (now built: 600 s) and at shutdown, or keep an append-only delta compacted while idle.

**Risks from 37 that touch this paper:**

| 37 | Risk | Section here |
|---|---|---|
| R2 | the librarian's recall has no deadline; recall can return nothing at ≥ 200k | §2 |
| R3 | the whole snapshot is rewritten on every vector change | §11.2 |
| R4 | rerank by re-embedding barely fits `recall_wait`; fixed by K-b (stored vectors) | §2 |
| R5 | hubs slow the context hook | §6.3, §10 |
| R6 | the tick rate has no lower bound on its period | §6.4 |
| R7 | per-turn context accumulates in the transcript | §10 |
| R9 | the first index takes two cores for ~14 min per 100k chunks | §9 |
| R12 | an embed batch holds the librarian's lock for ~270 ms; fixed by K-a | §1.2, §9 |

### 11.3 Parameters

| Name | Default | Meaning | Where set | Status |
|---|---|---|---|---|
| `knowledge.max_mb` / `target_pct` / `evict_batch` / `pass_seconds` | 2048 / 90 / 500 / 5 | knowledge store budget | `config/lucytop.yaml` | [built] |
| `knowledge.busy_timeout_ms` | 5000 | lock wait | `config/lucytop.yaml` | [built] |
| `knowledge.walk_batch` | 2000 | entries per stop-flag check | `config/lucytop.yaml` | [built] |
| recall p95 goal | ≤ 40 ms warm | effect check; met at ≤ 50k items, not at 200k (§11.2) | plan 29 | goal |
| `knowledge.recall_wait` / `fallback_wait` | 0.3 s / 0.2 s | the bounds that hold at any size | `config/lucytop.yaml` | [built] |
| `knowledge.snapshot_seconds` | 600 s | minimum time between snapshot saves (and at shutdown) | `config/lucytop.yaml` | [built] (37 R3) |
| 37 §7 live targets | recall p95 ≤ 150 ms through the socket, fallback < 1%; hook p95 ≤ 300 ms; ≤ 12 ticks a minute, tick p95 < 100 ms; embed ≥ 100 chunks/s | what the beta check measures | 37 §7 | beta check |

---

## 12. Theory and lineage

| Source | What it says | How it maps on | Where LucyTop deviates |
|---|---|---|---|
| **Collins & Loftus (1975)**, spreading activation | Concepts are nodes. Activation spreads along weighted links, decays, and stops at a threshold. | §6.3: 2-hop spread from the tick's inputs, top-20 fan-out, threshold 0.05, lazy decay $\tau$ = 30 min | Logarithmic hub damping, max (not sum) over incoming pushes, and a stoplist (machine graphs have hubs such as `localhost` and `/`). Activation is per voice. |
| **Hebb (1949)** | Co-active units strengthen their connection. | `co_occurs` with $w \leftarrow w+\eta(1-w)$; a used semantic jump becomes a `similar` edge | A saturating bounded rule. Edges also carry a timeline and provenance. |
| **Baddeley & Hitch (1974); Baddeley (2000)** | A capacity-limited working memory and an episodic buffer that binds sources. | The working set $W_v$, top 40, injected each turn; the focus monologue | Capacity in nodes and bytes, not items or seconds. Two buffers over one long-term graph. |
| **Baars (1988)**, global workspace | Specialist processes compete; the winner is broadcast to all. | the bus as the broadcast (one stream per voice since Dec 14; Beta 2 adds one shared "now" focus, §14.6); voices and their focus as specialists | No competition for the broadcast. Both voices write freely, and the anti-echo rule stops broadcast from becoming belief. |
| **Bartlett (1932)** | Remembering is reconstructive and schema-driven. | Memories as fluid text, rewritten by coalesce, history kept | Every rewrite is kept, so reconstruction is auditable. |
| **McClelland, McNaughton & O'Reilly (1995)**, CLS | A fast hippocampal store and a slow neocortical one, with offline interleaved consolidation. | Soft (fast, decays) vs hard (slow, versioned); dreaming | The slow store changes only by source. What experience generalises into is `norms` (plan 35 T6, [built]), not the baseline. |
| **Fillmore (1968)**, case grammar | Roles (agent, object, instrument, locative…) carry meaning independent of word order. | Statement roles; order-free sets; union and restriction | `from` merges instrument and evidence. Adds tense, status and confidence. |
| **Cormack, Clarke & Büttcher (2009)**, RRF | Fuse ranked lists by $\sum 1/(k+r)$ with $k=60$. | `recall()` over vector and BM25 lists | Additive recency and importance boosts after fusion. |
| **Anderson & Schooler (1991); Pavlik & Anderson (2005); FSRS** | Memory tracks the odds of future need; spaced practice raises stability. | The need-curve fit and stability (§14.1, §14.5) [beta 2 / beta 3] | Fitted to one owner's logs, not a human constant. |
| **Cowan (2001); Oberauer (2002); Dehaene & Changeux (2011)** | A focus of ~1, a core of ~4, and ignition into the workspace. | The focus core with enter and exit thresholds (§14.6) [beta 3] | 4 bounds the narrated core, not the context. |
| **Itti & Baldi (2009); Treisman (1964)** | Surprise captures attention; unattended input is attenuated, not dropped. | Surprise in the gate and the injection gain (§14.4) [beta 2 / beta 3] | Surprise is measured against `norm:<job>` percentiles, not a generative model. |
| **Park et al. (2023)**, Generative Agents | Retrieval = recency + importance + relevance. Reflection is triggered by an importance sum. | The boost terms; reflection triggers (plan 35 T7, [built]) | Relevance comes from RRF. Reflection is budgeted and citation-checked. Most upkeep needs no model. |
| **Packer et al. (2023)**, MemGPT / Letta | Virtual context: page memory in and out of the window; background memory management. | Context assembled each turn; re-seeding after compaction; dreaming | Paging by activation, not by the model's own tool calls. The working set is never queried. |
| **Gutiérrez et al. (2024)**, HippoRAG and HippoRAG 2 | Hippocampal indexing; retrieval by personalised PageRank over a KG. | Index memories; `mind(query)` by PPR [later] | No LLM extraction per passage. Structural edges come from the collector, exactly. |
| **Xu et al. (2025)**, A-MEM | Zettelkasten notes that link and evolve with an LLM. | `memory_links`; memories pointing to memories | Linking and the merge/split decision are geometric. The LLM writes text only, under budget. |
| **Rasmussen et al. (2025)**, Zep / Graphiti | A temporal KG with valid-time and transaction-time; never delete. | `valid_from` / `valid_to` on statement edges; contradiction keeps the old fact | No ~6–10 LLM calls per episode. Perceptions come from the collector at zero model cost. |

---

## 13. Open questions and post-beta research

*Formal model:* every direction here enters as a conservative extension (§F.5).

### 13.1 Open questions for the beta (measurable, answerable from data)

1. **Threshold calibration.** Do 0.72 / 0.75 / 0.80 / 0.85 / 0.60 match MiniLM's real cosine distribution on this corpus (§1.4)? Measure the nearest-neighbour cosine percentiles per kind family in the first two weeks. The same question applies to the `long` space before it is enabled (design 38 §3.3: its thresholds must be set first, and the 4b probes may propose them as drafts).
2. **RRF vs boost scale.** $w_r = w_i = 0.01$ are now set (§2.2). Check that the boosts reorder within, and never across, the head of the fused list (§2.1), through the held-out probe set. While no indexer sets $I(d)$, the importance term is 0.
3. **FTS5 tail, answered by 37.** Bounding the query to 8 terms isn't enough: FTS5 is 22 / 42 ms (p50 / p95) at 200k for content words, and 355 / 527 ms with common words (§11.1). The deadline is built (`knowledge.recall_deadline` 0.25 s, then the keyword leg alone). Dropping high-df terms and an `AND` pass first remain open (R2).
4. **The retrieval feedback loop.** Recall bumps `last_access`, which raises recency, which raises recall. Is it self-reinforcing? Watch the Gini coefficient of `uses` over time. Cap the bump to once per item per episode (**Proposal**).
5. **Merge/split stability** (§5.2). Count memories that are coalesced and then fragmented within 30 days.
6. **Hypothesis churn.** The retirement rate under the cap, and the share of retirements that were later confirmed by the collector (false negatives).
7. **Working-set recall.** Were the next request's entities already in $W_v$? Use it to tune $\tau$, $\delta$, $\theta_{\text{spread}}$ and $n_{\text{ws}}$.
8. **Hub damping.** Below `degree_cap` the built $1/\log_2(2+\deg)$ is gentler than $1/\sqrt{\deg}$; above it the $(500/\deg)^{1.0}$ factor is much stronger (§6.3). Do nodes just under the cap flood the working set? Measure the share of $W_v$ held by the top-1% degree nodes and the degree Gini (45a #6).
9. **The deadline gap** (37 R2). With `recall_deadline` 0.25 s now built, measure the empty-result rate at 200k with common-word queries. Target (37 §7): fallback < 1% of recalls.
10. **nomic vs Qwen for `long`** (38 ruling 2). Once `long` is on, compare the two on the 4b recall probes, using the owner's own questions, before any `model` Decision.
11. **The gate's false skips** (§4.3). For each gated task, measure the skip rate from `llm_calls` (`skipped: not novel`; `gate_counts`). In a weekly audit of 20 skipped inputs shown to the owner, count the ones that were new. Target (45 §4): ≤ 5%. Beta 2's surprise test (§14.4) is the fix for the "same line, different port" case.
12. **Automatic memory growth** (§4.4). With no daily cap, count automatic memories a day, their share still active after 30 days, and the owner's forgets in Control. If the active count grows without bound, the remedy is decay and archive (§3, §14.5), never a cap, by the owner's ruling.
13. **The owner's need curve** (§14.1). Which of the exponential, power and ACT-R fits wins on this owner's recall log, and how far is the fitted half-life from the configured 30 / 60 / 7 days?

### 13.2 Post-beta research directions (23: "graph and network theory for thought optimisation and pattern recognition and prediction and abstraction after beta") [later]

| Direction | Candidate methods | What it would change |
|---|---|---|
| **Graph and network theory for optimisation** | Hub damping by PageRank or eigenvector centrality instead of degree. Community detection (Louvain/Leiden; label propagation, Raghavan et al. 2007, already planned) for clusters and labels. Spectral sparsification to keep `mind.max_mb` with the least loss of spreading behaviour. | Principled $\rho(i)$ and pruning. Clusters that follow the graph as well as the vectors. |
| **Pattern recognition** | Frequent subgraph and motif mining over statements (gSpan; Yan & Han 2002). Temporal motifs on `changes`. Anomaly scores against `norms`. | "X tends to break after Y" relation memories found by counting rather than by a model. |
| **Prediction** | Link prediction (common neighbours, Adamic–Adar, Katz). Markov or $n$-gram models over working-set trajectories, for anticipation. Hawkes processes for bursty collector events. | Anticipation (`mind.anticipate`) with a measured hit rate. Bridge ideas ranked by predicted link probability. |
| **Abstraction** | Taxonomy induction over `is_a`. Formal concept analysis on role-tagged statements. Graph coarsening. MDL (minimum description length) as the criterion for coalescing: merge when the merged memory plus its exceptions is shorter than the originals. | Concepts as compressed summaries of subgraphs, with an objective instead of a fixed 0.85. |
| **Ideas as structural holes** | Betweenness, or Burt's (1992) constraint, for "an entrant that bridges two clusters". | A score for bridge ideas in place of a yes/no rule. |
| **Calibrated belief** | Learn $c_h$ from the history of confirmations (Platt scaling or isotonic regression per writer and relation). | Confidence that means a probability. Better retirement ordering. |

### 13.3 Who tunes these numbers [built: plan 35 T9–T10, design 26 §4.14]

Thresholds and weights under `memory.*` and `mind.*` are draft-only for the owner's doors and the voices. Guarded self-modification **is built and on** (`selfmod.enabled: true`, 23, Dec 14: "start on"). Its scope is a security list in code, `selfmod.SCOPE` (plan 35 T9):
- **prompts** (`PROMPTS`): `memory_propose`, `memory_coalesce`, `memory_fragment`, `file_summary`, `mind_reflect`, `mind_label`. A prompt candidate runs as a live trial and is **self-applied** on a win.
- **tunables** (`TUNABLES`), each with a code range $(lo, hi)$. As built, a tunable candidate is **never self-applied**: "a tunable cannot run live", so `trial.decide` files it as an ordinary owner draft carrying the review's numbers, marked not trialled. Self-applying tunables comes with Beta 2 (§14.3).

| Tunable | Default | Code range |
|---|---|---|
| `memory.thresholds.fast.novel_similarity` | 0.75 | 0.6–0.9 |
| `memory.thresholds.fast.novel` | 0.72 | 0.55–0.9 |
| `memory.thresholds.fast.join` | 0.80 | 0.65–0.95 |
| `memory.thresholds.fast.merge_similarity` | 0.85 | 0.75–0.97 |
| `memory.thresholds.fast.fragment_split` | 0.6 | 0.4–0.8 |
| `memory.reinforce` | 0.2 | 0.05–0.5 |
| `memory.archive_floor` | 0.05 | 0.01–0.2 |
| `memory.link_discount` | 0.5 | 0.2–0.8 |
| `mind.thresholds.fast.similar` | 0.75 | 0.6–0.9 |
| `mind.thresholds.fast.jump_similar` | 0.70 | 0.55–0.9 |
| `mind.eta` | 0.2 | 0.02–0.5 |
| `mind.gain` | 1.0 | 0.2–1.0 |
| `mind.share_gain` | 0.3 | 0.05–0.6 |
| `mind.recall_gain` | 0.5 | 0.1–0.8 |
| `mind.spread_factor` | 0.5 | 0.2–0.8 |
| `mind.spread_min` | 0.05 | 0.01–0.2 |
| `mind.floor` | 0.01 | 0.001–0.05 |

The cosine thresholds are the per-space keys the code reads, never their flat fallbacks. An import-time check (`check_scope`) keeps the scope out of `DENIED`, the guard, `ALLOWED`, the `selfmod.*` keys and the protected prompts (the voices', the Meta Prompter's and the proposer's): a widened scope never loads. Models, providers, `memory.auto.*` and `tasks.gate.*` stay outside it. This is the exemption from drafts-only approved in 26 §4.14 and confirmed on Dec 14 (35 ruling Q3).

**A step.** For a tunable $\theta \in [lo, hi]$, a proposed value $\theta'$ is admissible when

$$
\lvert \theta' - \theta \rvert \le \texttt{max\_step}\cdot(hi - lo), \qquad lo \le \theta' \le hi.
$$

With `max_step` 0.10, the largest move of `mind.eta` is 0.048 and of `memory.thresholds.fast.join` 0.03.

**Promotion rule for a prompt** (`trial.decide`). A share `trial_share` (0.5) of the knowledge task runs, chosen by a stable hash of the run id, goes to the candidate. $P$ is the held-out probe score: `probe_count` (20) recall and summary probes, each scored by the reciprocal rank of its expected hit in the top `probe_k` (10), rebuilt at most every `probe_refresh_days` (14). Paired probes freeze `pair_count` (6) held-out inputs, answered by base and candidate and scored by a blind judge. A judge-addressed line in an answer is stripped and costs `judge_penalty` 0.1. $G$ is the set of guard measures. For candidate $c$ against the incumbent $b$:

$$
\text{promote}(c) \iff n_c \ge \texttt{trial\_min} \;\wedge\; n^{\text{pair}}_c \ge \texttt{pair\_min} \;\wedge\; T_c \ge \texttt{trial\_days} \;\wedge\; \frac{P_c - P_b}{P_b} \ge \texttt{margin} \;\wedge\; \forall g \in G:\ g_c \succeq g_b \;\wedge\; \text{cooldown} \wedge \text{weekly cap}.
$$

A trial still short of runs after `trial_max_days` is discarded. **Rollback** (`trial.watch`): during `watch_runs` after a promotion, a drop of more than `rollback_margin` reverts it, with the evidence. Because `rollback_margin` < `margin`, a promoted change that only held its gain can't trigger its own rollback, which is the hysteresis that prevents flapping. **Review** (dreaming's `selfmod_review`): when the measures over `review_window_days` drift by more than `review_threshold` from their baseline, `selfmod_propose` is queued for one target, a prompt or a tunable in turn (profile `memory_judge`, §9.3). The measures are recall p50/p95, working-set and anticipation hit rates, near-duplicate and singleton share, tokens per memory, schema-valid rate, rejected-citation rate, reuse and owner corrections.

| Name | Default on `main` | Meaning |
|---|---|---|
| `selfmod.enabled` | **true** (23, Dec 14) | on; `freeze()` sets it false |
| `selfmod.max_step` | **0.10** of the range (ruled, 35 Q1) | largest move per change |
| `selfmod.margin` | **0.04** (ruled) | probe improvement needed to promote |
| `selfmod.rollback_margin` | **0.02** (ruled) | drop that triggers rollback, below the promote margin, as 26 requires |
| `selfmod.review_threshold` | **0.10** drift (ruled) | drift that queues `selfmod_propose` |
| `selfmod.review_window_days` | 7 | the window `review()` compares with the baseline |
| `selfmod.trial_share` | 0.5 | share of knowledge task runs routed to the candidate |
| `selfmod.trial_min` | 6 runs | runs of the candidate's own task before it can be promoted |
| `selfmod.trial_days` / `trial_max_days` | 3 / 14 | minimum trial age; a short trial is discarded after this |
| `selfmod.cooldown_days` / `max_per_week` | 0 / 0 (were 2 / 2; no count limit, 23 Dec 14) | days between promotions; promotions in any 7 days |
| `selfmod.watch_runs` | 10 | knowledge runs watched after a promotion |
| `selfmod.checkpoint_every` | 5 promotions | checkpoint cadence |
| `selfmod.probe_count` / `probe_k` / `probe_refresh_days` | 20 / 10 / 14 | held-out probes; hits a probe looks at; rebuild cadence |
| `selfmod.pair_count` / `pair_min` / `pair_bytes` | 6 / 3 / 128 KiB | paired probes frozen with a prompt trial; scored before a promotion; data kept |
| `selfmod.probe_calls_per_day` | 36 | gateway calls the paired probes may make (2 answers + 1 judge per input) |
| `selfmod.judge_penalty` / `judge_patterns` | 0.1 / five patterns | penalty per judge-addressed line stripped from an answer |
| `selfmod.ui_checkpoints` | 3 | checkpoints listed in Control |

The earlier values in this table (trial share 20%, 50 runs, cooldown 7, watch 100) were proposals. The `main` values above replace them; with `trial_min` 6, a promotion rests on the paired probes more than on run counts.

Every promotion is a numbered version (kind `selfmod:<name>`, a `selfmod.promoted` event, a decided action marked ✓). A checkpoint is taken every `checkpoint_every` promotions, and `restore` puts all of them back in one transaction. `freeze()` stops it. Invariant **I21**: every self-applied $\Theta$ change has a version, and `revert` restores the exact prior value. Control (F8) gains a Self-modification row, and the CLI gains `--selfmod status|versions|revert|checkpoint|restore|freeze|unfreeze` (plan 35 T12).

---

## 14. Beta 2 and Beta 3: metacognition, attention and self-tuning [beta 2] / [beta 3]

*Formal model:* every item is a conservative extension (§F.5). Stability (§14.5) changes `decay` and `reinforce`, so I8–I10 are re-proved in the existing invariant tests (46 T6). Self-apply of tunables extends I21 to them (46 T3).

The owner's rulings of Dec 14 (23) make the librarian LucyTop's **metacognition**. It assesses how well the mind works, reflects, and tunes the mind's settings slowly, explaining every change. Design 45 gives the design, 45a the research (priors, ranges and signals, each graded strong, moderate or speculative), and plan 46 the build. 23 ("yes to both", "put it all in 2") moved plan 46 Phase A, surprise in the gate and the recall-recency carve-out into **Beta 2**. The model changes in Phase B are **Beta 3**. Nothing in this section is on `main`. Where 45a gives a form without a value, the value is **not yet set**.

### 14.1 The owner's need curve [beta 2: 46 T1; 45 #1]

Anderson & Schooler (1991): memory tracks the environment's odds that an item will be needed again. LucyTop can measure those odds rather than borrow a human constant. At each recall, log every top-3 item's $(a, n, \Delta)$: age since last use, prior uses, and their spacing. Also log whether the turn used it (`mark_used`). Then fit $P(\text{needed in the next day} \mid a, n)$ with three models and compare them by log-likelihood:

$$
\text{exponential: } R = 2^{-a/h},\qquad
\text{power (FSRS): } R = \Bigl(1 + \tfrac{19}{81}\,\tfrac{a}{S}\Bigr)^{-1/2},\qquad
\text{ACT-R: } B = \ln \sum_{j=1}^{n} t_j^{-d},\ d = 0.5\ \text{prior}.
$$

Here $t_j$ is the time since the $j$-th use. The fit is offline and bounded, and it changes no behaviour by itself. It gives each decay setting an owner-specific value, and tells whether 30, 60 and 7 days are far off (§13.1 question 13). The **recall-recency carve-out** (23, 45 §7 #1, 46 T3) lets `knowledge.half_life_days.<kind>` self-tune within code ranges: default 7–90, memory 14–180, episode 2–30. It doesn't move until this fit has enough data.

### 14.2 Self-assessment signals [beta 2: 46 T1; 45 §4, 45a §2.3]

Each signal is read over 7 days against its own baseline. The targets are starting points; the hard rule is that a signal never falls below its baseline by more than `rollback_margin`.

| Signal | Definition | Target | New? |
|---|---|---|---|
| anticipation hit | $\lvert A \cap U\rvert / \lvert A\rvert$ | ≥ 0.3, rising | exists |
| working-set hit | next request's entities already in $W_v$ | ≥ 0.5, rising | exists |
| recall usefulness | share of top-3 recalled items used in the turn | ≥ 0.3 | new |
| resurrection rate | archived items later needed: a top-3 hit, or re-created at $\cos \ge 0.85$ | ≤ 2% | new |
| near-duplicate / singleton share | — | ≤ 5% / 30–70% (never push singletons to 0: need odds are power-law) | exists |
| gist adoption | gist memories recalled and used within 30 d | ≥ 50% | new |
| hypothesis calibration | per confidence bin, $\lvert \overline{\text{conf}} - \text{confirmed rate}\rvert$ | ≤ 0.1 | new |
| established contradictions | established memories contradicted within 30 d | ≤ 5% | new |
| gate false skips | weekly audit of 20 skips, shown to the owner | ≤ 5% | new |
| focus flicker | A → B → A within 2 ticks | ≤ 1 an hour | new |
| owner corrections | — | falling; any rise is the first rollback reason | exists |
| recall p95, tick p95 | — | guards only: < 250 ms / < 100 ms | exists |

### 14.3 Self-tuning by the librarian [beta 2: 46 T2–T4; 45 §3]

The method is a new section of `config/prompts/meta_prompter.md` (owner-authored, protected from selfmod; draft text in 45a §5), and the librarian follows it:
1. read the signals;
2. pick the **one** tunable whose signal is worst against its target, skipping any still in its pause or in an open trial;
3. propose one value, moved toward the 45a prior until a trial loses, then along the signal (23: "step 3 as (b)"), inside its code range and at most `max_step` away;
4. run an **offline paired replay**: the same logged window, replayed with the base and the candidate, scored on the tunable's signal, with no LLM judge and nothing live changed;
5. apply only on a win, as a `selfmod:<name>` version carrying its evidence;
6. watch, and roll back on a drop;
7. **explain every outcome**: old → new, why, and what to watch, in the librarian's stream, as a `selfmod.explained` bus act, and as a dated entry in `journals/librarian.md` in Stacks;
8. stay inside the box.

**Replay rule.** For a tunable with signal $\sigma$ and replay scores $\sigma_b$, $\sigma_c$ on window $W$:

$$
\text{apply}(c) \iff \frac{\sigma_c(W) - \sigma_b(W)}{\lvert\sigma_b(W)\rvert} \ge \texttt{margin} \;\wedge\; \forall g \in G:\ g_c(W) \ge g_b(W) - \texttt{rollback\_margin} \;\wedge\; \text{pacing}.
$$

On a loss the base is kept, and that tunable is not tried again for $2\times$ its pause.

**Settled (23, Dec 14):** a replay trial must beat the base by `selfmod.margin` (0.04) on the signal, over at least `trial.replay.min_pairs` (30) pairs; `trial.replay.min_margin` aligns to `selfmod.margin` (was an open question between 0.01 and 0.04). With too little history (under 7 days of signals), nothing is proposed: the librarian says why once, and never divides by zero.

**Pacing by class** *(superseded, 23 Dec 14: self-tuning is continuous; `selfmod.tune.per_day`, `max_per_week` and `cooldown_days` are 0, `min_days` is 0 by default, and a tunable changes again once its last change has enough new samples to judge, `selfmod.tune.min_samples` per signal; the classes below survive only as why some signals need more samples)*. These are `selfmod.tune.*` settings: owner-only, outside SCOPE, with floors in code. None is in `config/lucytop.yaml` on `main` yet; they are on feature/p46 (`selfmod.tune.per_day` 1, `min_days` {fast 3, thresholds 7, slow 28}; code floors `PER_DAY_MAX` 1 and `MIN_DAYS`).

| Class | Members | Pause between changes | Why (45a §2.3) |
|---|---|---|---|
| fast | gains, spread, $\tau$, $\eta$, focus | ≥ 3 d | activation lives hours; about 100 turns show an effect |
| thresholds | cosines, `link_discount` | ≥ 7 d | about 50 new candidate items are needed |
| slow | half-lives, stability, archive floor, gist | ≥ 28 d | a forgetting change shows only after a retention interval (Cepeda's ridgeline: 10–20% of a 30–90 d horizon) |

One change at a time, across all classes, with no count limit (was at most `selfmod.tune.per_day` = 1 a day, with `cooldown_days` 2 and `max_per_week` 2). **Whole numbers** (23, plan 46 T3): when `max_step` × range < 1 and the range is ≤ 10, a count moves by exactly ±1. It is always slow class, and at `max_step` 0 nothing moves.

**Scope widening** (46 T3; 45a §2.2 ranges, recommended, not yet in code):

| Key | Prior | Range (45a) | Signal | Class |
|---|---|---|---|---|
| `mind.tau_minutes` | 30 | 10–120 | working-set hit, anticipation hit | fast |
| `mind.working_set` | 40 | 20–60 | anticipation hit per token | fast |
| `mind.focus_core` (new) | 4 | 3–5 | focus flicker; core hit rate | fast |
| `mind.focus_enter` / `focus_exit` (new) | 0.6 / 0.4 | enter 0.5–0.8; exit ≤ enter − 0.15 | focus flicker | fast |
| `mind.edge_half_life_days` | 7 (30 as a backstop once §14.7 exists) | 3–60 | anticipation hit; degree Gini | slow |
| `mind.window_seconds` | 120 | 60–600 | jump use rate; anticipation hit | fast |
| `memory.half_life_days` (or $S_0$) | 30 ($S_0$ 2.3 d) | 14–120 ($S_0$ 1–10 d) | resurrection; reuse; the need curve | slow |
| `memory.min_gap` (new) | 1 h / 1 episode | 0.5–24 h | reuse of reinforced memories | slow |
| `memory.repeat_uses` / `established_successes` | 3 / 3 | 2–5 / 2–5 | established contradictions | slow (±1) |
| `stacks.gist.min_episodes` / `window_days` / `min_days` | 3 / 30 / 3 | 2–5 / 14–60 / 1–5 | gist adoption | slow |
| `knowledge.half_life_days.<kind>` | 30 / 60 / 7 | default 7–90, memory 14–180, episode 2–30 | recall usefulness, probe MRR | slow |

45a also narrows several existing ranges, e.g. `mind.spread_factor` 0.3–0.6, so that a two-hop push stays below a direct input. Never in scope: safety, budgets, providers, the guard, `memory.auto.*`, the `tasks.gate.*` thresholds and `selfmod.*`.

### 14.4 Surprise in the gate [beta 2: 46 T10a; 45 #4]

Cosine novelty misses "the same line, a different port". Bayesian surprise, from Itti & Baldi, predicts attention better. LucyTop already has the expectation model it needs: the `norm:<job>` documents (§9.1 step 5). An input passes the gate when any of these holds:

$$
\operatorname{pass}_t(x) \iff \neg\operatorname{skip}_t(x)\ (\S 4.3) \;\vee\; \exists\, v \in \text{numeric}(x):\ v \notin [p_{10}, p_{90}]_{\text{norm}} \;\vee\; \text{an identity field changed},
$$

with at most `tasks.gate.max_skips` = 10 consecutive skips and at least one real call per 24 h (floors in code). The thresholds stay the owner's. **[beta 3]** In the mind, injection gain scales with surprise $\sigma \in [0,1]$: $g = g_{\text{base}}\,(0.3 + 0.7\,\sigma)$. This is Treisman's attenuation: unattended input is weakened, not dropped, and breaks through when salient. How $\sigma$ is computed is **not yet set**. **Proposal:** the share of an input's numeric fields outside the norm's p10–p90, or 1 for a changed identity field.

### 14.5 Stability that grows with spaced use [beta 3: 46 T6; 45 #2]

Today a memory used 100 times over a year and one used once both halve every 30 days once unused, because reinforcement only restarts the clock (§3.3). The two-component model behind SuperMemo and FSRS fixes this, and the spacing and testing effects are among the strongest results in memory research. Each memory gains a stability $S$, in days, and its retrievability is

$$
R(t) = \Bigl(1 + \tfrac{19}{81}\,\tfrac{t}{S}\Bigr)^{-1/2},\qquad R(S) = 0.9.
$$

A **use** at retrievability $R$ updates

$$
S \leftarrow S\,\Bigl(1 + g\,S^{-\beta}\bigl(e^{\gamma(1-R)} - 1\bigr)\Bigr),
$$

and a re-exposure gets one third of that gain. Nothing is gained within `memory.min_gap`, so massed repetition adds little. The initial stability follows the depth of encoding: explicit 14 d, reasoned 4 d, auto 1 d. A memory is archived when $R < 0.2$ and it has been unused for $2S$. Pinned and hard memories keep $R \equiv 1$ (I9). Recall's recency term can use $R$ directly.

**Continuity with today.** Under this curve $R = 1/2$ at $t = 3 \cdot \tfrac{81}{19}\,S \approx 12.8\,S$. With 45a's prior $S_0 = 2.3$ d that is ≈ 29 d, which is today's 30-day half-life. A memory starts where it does now and forgets more slowly only as spaced uses raise $S$.

| Parameter | Value | Source |
|---|---|---|
| $g$ (stability gain; replaces `memory.reinforce` as the gain) | prior 3, range 1–9 | 45a §2.1 |
| $\beta$, $\gamma$ | **not yet set** (45a gives the form only) | **Proposal:** fit them on the need-curve log (§14.1), starting from FSRS's published defaults |
| $S_0$ by encoding | 14 / 4 / 1 d (explicit / reasoned / auto) | 45a #2 |
| archive | $R < 0.2$ after $2S$ unused | 45a #2 |
| `memory.min_gap` | 1 h / 1 episode | 45a §2.2 |

### 14.6 A focus core inside the working set [beta 3: 46 T7; 45 #3; Beta 2 ships plan 44's simple focus first]

The evidence is nested (Cowan 2001; Oberauer 2002): a focus of about one item, a direct-access core of about 4, and an activated periphery with no hard cap. The owner's "focus" and "attention" map onto these layers (23). An LLM can use far more than 4 items, so 4 is the size of the **narrated core**, not a context cap. With $K$ = `mind.focus_core` = 4, the core $C_v \subseteq W_v$ evolves with ignition and hysteresis (GNW; Dehaene & Changeux 2011):

$$
i \text{ enters } C_v \iff a_v(i) \ge \theta_{\text{enter}} = 0.6 \;\wedge\; \operatorname{rank}_v(i) \le K,\qquad
i \text{ leaves } C_v \iff a_v(i) < \theta_{\text{exit}} = 0.4 \;\vee\; \text{displaced by a margin } 0.1.
$$

The core's top item is **the focus**. **Beta 2** ships two simpler pieces first: plan 44's focus card, and 45b item 4, one shared global-workspace "now" slot $N(t)$ with hysteresis, which owner speech always wins: $N(t) = \text{owner}$ for an owner line, else the incumbent is replaced only by a candidate that beats it by a margin (**not yet set**; **Proposal:** the same 0.1 as the core). The stream writes one "focus → X" line per change. Recall and anticipation seed from the core at weight 1 and from the periphery at 0.3. The gap $\theta_{\text{enter}} - \theta_{\text{exit}} \ge 0.15$ is what stops an A → B → A flicker between near-equal nodes.

### 14.7 Homeostatic downscaling and contingency [beta 3: 46 T8; 45 #6]

Interference research attributes most forgetting to intervening material, not elapsed time, so a laptop closed for two weeks should not lose its associations. The rule taken from synaptic homeostasis is an engineering one only, since the biology is contested. In each dream cycle, for each node $i$ with soft out-weights $w_{ij}$:

$$
w_{ij} \leftarrow w_{ij}\cdot\min\Bigl(1,\ \frac{W_{\text{node}}}{\sum_k w_{ik}}\Bigr),\quad W_{\text{node}} = 5;\qquad \text{then prune } w < \texttt{prune\_weight} = 0.1.
$$

This keeps relative structure and bounds the graph while learning goes on. `mind.edge_half_life_days` becomes a 30-day backstop. Co-occurrence follows contingency (Rescorla–Wagner) rather than mere co-occurrence. The Hebbian increment is scaled by a clipped PMI:

$$
\Delta w_{ij} = \eta\,(1 - w_{ij})\cdot \operatorname{clip}\bigl(\operatorname{PMI}(i,j)\bigr),\qquad \operatorname{PMI}(i,j) = \log\frac{p(i,j)}{p(i)\,p(j)}.
$$

The clip bounds are **not yet set**. **Proposal:** $[0, 1]$ after dividing by $-\log p(i,j)$, which is normalised PMI, so $\Delta w$ stays within today's $\eta(1-w)$. Hubs stop dominating spread, which complements `degree_cap`.

### 14.8 The Stacks → memory gist [beta 2: plan 42 T9; 45 #7]

Stacks is the external library, the mind is what is active, and memories are what is "in one's head" (23). The flow is Stacks → mind → memory. A page's use counts when it **entered attention**, meaning it was in an assembled context. As planned in 42, a page used in $\ge$ `stacks.gist.min_episodes` (3) distinct episodes within `stacks.gist.window_days` (14) is distilled while dreaming into a short gist memory, with provenance `doc:stacks/<path>`. 45 #7, folded into Beta 2 as a default, makes the rule spaced:

$$
\operatorname{gist}(p) \iff \lvert E_p \rvert \ge 3 \;\wedge\; \lvert \operatorname{days}(E_p) \rvert \ge 3 \;\wedge\; E_p \subseteq [t - 30\,\text{d}, t].
$$

A gist goes through the auto gate (§4.4) or a Decision, never directly in. A page edit marks its gist stale. `stacks.*` is not in `config/lucytop.yaml` on `main` yet.

### 14.9 Living pages, analogies and fixed truths [beta 2 / beta 3]

- **Reconsolidation-gated revision** [beta 2, 45 #5, folded into the coherence step]. A page is revised only when it entered attention recently *and* either a trusted fact contradicts it, or a newer memory or page overlaps it ($\cos \ge 0.8$) and adds content. A small mismatch is edited in place; a large one becomes a new section or page. Established content and gists need two independent mismatches. Fixed text is owner-only, and a conflict with it is a Decision. Removed text stays in the page's git history.
- **Structure-mapped analogies** [beta 3, 46 T9; 45 #8; Gentner 1983, MAC/FAC]. Candidates are retrieved by cosine (surface), and accepted by structure: a `like` statement needs at least 2 aligned relations between the two items' grammar subgraphs, and its `because` must name them. Analogies and `example_of` statements stay hypotheses, never `may_act`.
- **Fixed truths** (23). The owner's `fixed: true` pages and ```fixed blocks are hard truths. They may act like the owner's other statements and never decay, like pinned memories (I9).
- **Links are weak** (23). A link is only a reference in text (`[[memory:<id>]]`, `[[stack:<page>]]`). Connection is semantic, and it is realised only as the mind's similarity and mention edges (§6). There are no stored link records.

### 14.10 Two clocks and three voices [beta 2: 23, 44, 45b]

- **Two clocks.** The mind is continuous: activation, decay, streams, the bus and the librarian's ideas move in real time. The voices are turn-based and **sample** it at each turn, through a "since your last turn" block that gives elapsed time, what the voice heard, focus changes and fact ages. "Since your last turn" is part of the wake packet (51). A voice is woken by the owner, a spoken line from the other voice (inner speech never wakes), or a surprise or forecast worth raising, only through Initiative's rules (quiet time, budgets, F12).
- **Three streams, all heard.** Lucy, Luke and the librarian each write only their own stream, and all three hear all three. Every stream line is ingested into each listener's mind: the speaker's own lines at gain $g$ and the others' at $\gamma_{\text{share}}$ = 0.3. Listening never wakes a voice by itself. The librarian's 💡 ideas are hypotheses, triggered by surprise and recording the surprise behind them.
- **Consensus, bounded.** In the owner's group chat, an unaddressed line goes to Lucy and Luke both. They discuss as peers (`chat.rounds` is retired; loops are caught by meaning, and Luke closes or recaps with `done:`/`open:`/`recap:`), then either agree ("✓ agreed: <plan>") or end with both views side by side. "agreed" must carry a reason and a counter-point, and each voice states its view before reading the other's (45b). The librarian tracks the agreement rate as a guard against sycophantic consensus. Only the owner settles a Decision in the chat.
- **Confidence.** Answers carry a confidence line, calibrated by the librarian against §14.2's calibration signal. Low confidence routes to recall, the other voice or the owner.

"Bicameral", "consciousness" and "dreaming" are metaphors for scheduling and visibility, not claims about experience (45 §6, 45a §4).

### 14.11 The seven 45b items as measures [beta 2: 23 "put it all in 2"]

45b gives these as behaviours. Their numbers are **not yet set**, and no task in plans 42, 44 or 46 names them yet (45b ⚠). The forms below are this paper's, written so each can be measured:

| # | Item | Measure | Proposal |
|---|---|---|---|
| 1 | each voice's model of the owner and of the other voice, as hypotheses | mismatch rate: model statements later contradicted by the owner or the collector | flag when it is above 0.2 over 7 d |
| 2 | guard against sycophantic consensus | agreement rate $A = \lvert\text{agreed}\rvert / \lvert\text{threads}\rvert$; an "agreed" needs a reason and a counter-point | flag when $A > 0.9$ over 20 threads |
| 3 | a calibrated confidence line | calibration error $\text{ECE} = \sum_b \tfrac{n_b}{n}\lvert \overline{\text{conf}}_b - \text{acc}_b\rvert$ over bins $b$ (§14.2 target ≤ 0.1) | 5 bins; low confidence below 0.5 routes to recall, the other voice or the owner |
| 4 | one shared "now" slot | flicker of $N(t)$ (§14.6) | ≤ 1 an hour |
| 5 | ideas triggered by surprise | share of 💡 ideas carrying their surprise; their use rate | every idea records $\sigma$ (§14.4) |
| 6 | inner speech condensed, expanded on disagreement, low confidence or surprise | stream bytes per turn | expand when confidence < 0.5, $\sigma$ high, or no agreement |
| 7 | time header and fact ages | share of turns whose "since your last turn" block fits its bytes | within `context_bytes` |

### 14.12 What is deliberately not copied (45 §6, 45a §4)

Human capacity limits as context caps; human time constants; retrieval-induced forgetting (recalling one fact must never hide its neighbours); reconsolidation's loss of the original (history is kept); decay of trusted facts (I9, fixed truths); emotion as salience (use surprise, owner mentions, open Decisions and errors instead); synaptic homeostasis as settled biology; cosine numbers borrowed from neuroscience; the bicameral mind beyond metaphor; free energy as a master equation; and any claim that the voices are conscious.

---

## References

- Anderson, J. R., & Schooler, L. J. (1991). Reflections of the environment in memory. *Psychological Science* 2(6).
- Baars, B. J. (1988). *A Cognitive Theory of Consciousness*. Cambridge University Press.
- Baddeley, A. D., & Hitch, G. (1974). Working memory. *Psychology of Learning and Motivation* 8.
- Baddeley, A. D. (2000). The episodic buffer. *Trends in Cognitive Sciences* 4(11).
- Bartlett, F. C. (1932). *Remembering*. Cambridge University Press.
- Burt, R. S. (1992). *Structural Holes*. Harvard University Press.
- Cepeda, N. J., Pashler, H., Vul, E., Wixted, J. T., & Rohrer, D. (2006). Distributed practice in verbal recall tasks. *Psychological Bulletin* 132(3); Cepeda et al. (2008). Spacing effects in learning: a temporal ridgeline of optimal retention. *Psychological Science* 19(11).
- Carpenter, G. A., & Grossberg, S. (1987). A massively parallel architecture for a self-organizing neural pattern recognition machine. *CVGIP* 37.
- Collins, A. M., & Loftus, E. F. (1975). A spreading-activation theory of semantic processing. *Psychological Review* 82(6).
- Collins, A. M., & Quillian, M. R. (1969). Retrieval time from semantic memory. *JVLVB* 8(2).
- Cowan, N. (2001). The magical number 4 in short-term memory. *Behavioral and Brain Sciences* 24(1).
- Cormack, G. V., Clarke, C. L. A., & Büttcher, S. (2009). Reciprocal rank fusion outperforms Condorcet and individual rank learning methods. *SIGIR*.
- Dehaene, S., & Changeux, J.-P. (2011). Experimental and theoretical approaches to conscious processing. *Neuron* 70(2).
- Dhillon, I. S., & Modha, D. S. (2001). Concept decompositions for large sparse text data using clustering. *Machine Learning* 42.
- Ethayarajh, K. (2019). How contextual are contextualized word representations? *EMNLP*.
- Fillmore, C. J. (1968). The case for case. In Bach & Harms (eds.), *Universals in Linguistic Theory*.
- Gentner, D. (1983). Structure-mapping: a theoretical framework for analogy. *Cognitive Science* 7(2). Forbus, K. D., Gentner, D., & Law, K. (1995). MAC/FAC. *Cognitive Science* 19(2).
- Gutiérrez, B. J., et al. (2024). HippoRAG. arXiv:2405.14831; HippoRAG 2, arXiv:2502.14802.
- Hartigan, J. A. (1975). *Clustering Algorithms*. Wiley.
- Hebb, D. O. (1949). *The Organization of Behavior*. Wiley.
- Itti, L., & Baldi, P. (2009). Bayesian surprise attracts human attention. *Vision Research* 49(10).
- Lee, D., et al. (2001). LRFU: a spectrum of policies that subsumes LRU and LFU. *IEEE Trans. Computers* 50(12).
- Lin, K., et al. (2025). Sleep-time compute. arXiv:2504.13171.
- Litzkow, M., Livny, M., & Mutka, M. (1988). Condor: a hunter of idle workstations. *ICDCS*.
- Markou, M., & Singh, S. (2003). Novelty detection: a review. *Signal Processing* 83(12).
- McClelland, J. L., McNaughton, B. L., & O'Reilly, R. C. (1995). Why there are complementary learning systems in the hippocampus and neocortex. *Psychological Review* 102(3).
- Oberauer, K. (2002). Access to information in working memory: exploring the focus of attention. *JEP: LMC* 28(3).
- Packer, C., et al. (2023). MemGPT: towards LLMs as operating systems. arXiv:2310.08560.
- Park, J. S., et al. (2023). Generative agents. arXiv:2304.03442.
- Pearl, J. (1988). *Probabilistic Reasoning in Intelligent Systems*. Morgan Kaufmann.
- Pavlik, P. I., & Anderson, J. R. (2005). Practice and forgetting effects on vocabulary memory: an activation-based model of the spacing effect. *Cognitive Science* 29(4).
- Quillian, M. R. (1968). Semantic memory. In Minsky (ed.), *Semantic Information Processing*.
- Raghavan, U. N., Albert, R., & Kumara, S. (2007). Near linear time algorithm to detect community structures. *Phys. Rev. E* 76.
- Rasmussen, P., et al. (2025). Zep: a temporal knowledge graph architecture for agent memory. arXiv:2501.13956.
- Rescorla, R. A., & Wagner, A. R. (1972). A theory of Pavlovian conditioning. In Black & Prokasy (eds.), *Classical Conditioning II*.
- Reimers, N., & Gurevych, I. (2019). Sentence-BERT. *EMNLP*.
- Robertson, S., & Zaragoza, H. (2009). The probabilistic relevance framework: BM25 and beyond. *FnTIR* 3(4).
- Teyler, T. J., & DiScenna, P. (1986). The hippocampal memory indexing theory. *Behavioral Neuroscience* 100(2).
- Tononi, G., & Cirelli, C. (2014). Sleep and the price of plasticity. *Neuron* 81(1).
- Treisman, A. M. (1964). Selective attention in man. *British Medical Bulletin* 20(1).
- Wang, W., et al. (2020). MiniLM. arXiv:2002.10957.
- Wilson, M. A., & McNaughton, B. L. (1994). Reactivation of hippocampal ensemble memories during sleep. *Science* 265.
- Wixted, J. T., & Ebbesen, E. B. (1991). On the form of forgetting. *Psychological Science* 2(6).
- Xu, W., et al. (2025). A-MEM: agentic memory for LLM agents. arXiv:2502.12110.
- Yan, X., & Han, J. (2002). gSpan: graph-based substructure pattern mining. *ICDM*.
