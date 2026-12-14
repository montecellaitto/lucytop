# 33 · The mathematics of the mind

*Dec 14 2026. A paper for engineers: the formulas, parameters and theory behind LucyTop's knowledge library, memories, state of mind and grammar of thought. Its centre is a formal model (§F): the state, the operations as transitions, numbered invariants with their property tests, and the rules for extending it. Section P shows the whole process as flowcharts. It adds no decisions. Where it needs a number the sources don't give, it says **not yet set** and offers a range marked **Proposal**, for the owner to accept or change through the usual draft path.*

**Sources, and which wins.** `23_Direction_Decisions.md` (newest sections), `26_Design_Knowledge_Library_and_State_of_Mind.md`, `26a_Research_Vector_Store_and_State_of_Mind.md`, `32_Design_Grammar_of_Thought.md` (§1–§16), `29_Plan_Stage4a_Knowledge_Baseline.md` (its parameter names and defaults are authoritative), `31_LucyTop_Control_Plane_Paper.md`, `config/lucytop.yaml`, and the built code under `src/lucytop/knowledge/` on the stage-4a worktree. Where they conflict, the newer source wins: 23 over 26, and plan 29's *Execution corrections* over its task bodies. Paper 31 has no §2.2. Its theory of mind is in §2.1 ("Theoretical core") and §4.13–§4.15, and those sections are used here.

**Status labels**, one on each item:

| Label | Meaning |
|---|---|
| **[built]** | Code and config exist on the stage-4a worktree (plan 29 Tasks 1–5 and 7b). Not yet merged to `main`. |
| **[beta]** | Specified for the beta: plan 29 (Tasks 6–13 and the 7b additions), plan 20 Task 12, or design 32. Not built yet. |
| **[later]** | Stage 4b or after: design 26 §8 "4b", the research track, or after the beta (23). |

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
| `perceive(rows, job)` | rows come from the collector | $E' = E \cup \mathrm{keys}(\text{rows})$, with $\ell$ updated. Each row's statements are added with $\mathrm{st} = \text{fact}$, $\mathrm{src} = \text{collector}$. An entity $e$ absent from a complete reading gets $\mathrm{vt}(e) = t$, and so do its structural statements. | [beta] T10 |
| `narrate(records, mapping)` (query) | none | returns statements with $\mathrm{text} \ne \varepsilon$. An unmapped record gives one plain sentence; literals keep their field. | [built] |
| `ingest(event)` | none | adds episode and memory nodes and `mentions` statements. `co_occurs`: $w' = w + \eta(1-w)$. `similar`: top 5 with $\cos \ge$ `mind.similar`. | [beta] T10 |

**Memories:**

| Operation | Pre | Post | Status |
|---|---|---|---|
| `remember(text, form, pinned, src)` | text is non-empty after masking | a new active $m$ with $u = n^{\pm} = 0$, mat = unverified, $h$ from `knowledge.half_life` ($\infty$ if pinned), and $s_0 = 1$ (**Proposal**: initial strength not yet set). Journaled. | [beta] T8 |
| `candidate(x)` | $x$ soft | if $\operatorname{novel}(x)$ (§4): queue `memory_propose`, whose result is a `remember`. Else `reinforce`$(\arg\max_m \cos(x,m))$. Hard $x$: refused. | [beta] T8 |
| `recall(q, …)` (**query**) | none | returns hits ranked by `final` (§2). Pure: $\mathcal{M}$ is unchanged. | [beta] T7 |
| `touch(hits)` | the hits came from a recall | batched `last_access` bump on chunks; and `inject` when `agent` is given | [beta] T7 |
| `reinforce(m, src)` | $m$ active, soft | $u' = u + 1$, $\mathrm{srcs}' = \mathrm{srcs} \cup \{src\}$, $s_0' = s_m(t) + \alpha_r(1 - s_m(t))$ (step not yet set, §3), $t_0' = t$. mat rises if a threshold is crossed. | [beta] T8 |
| `decay(Δ)` | $\Delta \ge 0$ | $t' = t + \Delta$. Nothing else is stored: $s$, $a$ and $w$ are lazy functions of $t$. | [beta] |
| `coalesce(X)` | $X \subseteq$ one cluster, $\lvert X \rvert \ge$ `merge_min`, pairwise $\cos \ge$ `merge_similarity`, all soft and active | a new $m^{*}$: counters summed, srcs and links unioned, mat max, $s_0(m^{*}) = \max_{x \in X} s_x(t)$ and $t_0 = t$ (§F is otherwise silent on strength: the maximum, so consolidation never weakens the strongest member), hist holds the originals. Each unpinned $x \in X$ gets ms = superseded and sup = $m^{*}$; pinned members stay active. Links and mind edges are contracted by $\pi$ (§5.3). The operation checks its own precondition and refuses (writes nothing) when it fails: count, status, softness and one cluster always; the pairwise similarity wherever the vectors are at hand (dreaming and the librarian hold the engine; an owner's approval in another process re-checks the rest). | [beta] T9 |
| `fragment(m)` | $\operatorname{split}(m)$ (§5.2), not pinned, active, soft | parts $q_1..q_r$ and an index $\iota$ with $q_a \xrightarrow{\text{part\_of}} \iota$; $m$ gets ms = superseded, sup = $\iota$; incoming links are re-pointed to $\iota$ | [beta] 7b |
| `archive(m)` (= `forget`) | $m$ active. Pinned: only the owner's explicit forget ($\mathrm{src}$ = owner); a voice's or a task's forget of a pinned $m$ is refused. Upkeep (dreaming's archive pass) never archives a pinned or hard $m$ | ms = archived, journaled as the owner's action when the owner forgot it. The row and its history are kept. | [beta] T8, T9 |
| `pin(m)` | $m$ exists | pinned = true, $h = \infty$, $s_0 = s_m(t)$ (frozen at its current value) | [beta] T8 |

**Attention:**

| Operation | Pre | Post | Status |
|---|---|---|---|
| `inject(v, N, g)` | $g \in \mathbb{U}$ | for $i \in N$: $a' = a_v(i,t) + g(1 - a_v(i,t))$, stamp $t$ (**Proposal** form, §6.3) | [beta] T10 |
| `tick(v)` | none | spreading by the §6.3 rule: ≤ 2 hops, ≤ 20 out-edges per node, stoplist skipped, values clipped to $\mathbb{U}$ | [beta] T10 |
| `share(v → u, N, reason)` | $N \subseteq V$ | `inject(u, N, share_gain)`, tagged $v$. $S$, $M$ and $\Theta$ are unchanged. | [beta] T10 |
| `note(v, text, task?)` | none | appends to $\Pi_{\text{shared}}$, or to $\Pi_{\text{focus}}(v, task)$. Then `ingest`. | [beta] T11 |

**Belief:**

| Operation | Pre | Post | Status |
|---|---|---|---|
| `hypothesise(σ, v)` | $\mathrm{src} \in \mathcal{V} \cup \{\text{model}, \text{task}\}$, $\mathrm{conf} \ge$ `min_conf` | $\sigma$ added with st = hypothesis, voice $v$; then `retire_cap` | [beta] 7b |
| `assert_fact(σ)` | $\mathrm{src}(\sigma) \in A$ | $\sigma$ added with st = fact; then `contradict` for any conflict (§7.4) | [beta] |
| `confirm(h, e)` | $h \in H$, `may_act(e)`, same key $\kappa$ | st(h) = confirmed, src(h) = src(e) | [built] |
| `contradict(σ_old, σ_new)` | both facts, conflicting, $\mathrm{at}(\sigma_{\text{new}}) > \mathrm{at}(\sigma_{\text{old}})$ | $\mathrm{vt}(\sigma_{\text{old}}) = \mathrm{at}(\sigma_{\text{new}})$, st = contradicted; $\sigma_{\text{old}}$ is kept | [beta] T10 |
| `retire_cap()` | none | while a cap is exceeded (§8), the non-exempt $h$ with the smallest $\rho(h) = \mathrm{conf}\cdot s_h(t)$ (oldest first) gets st = retired | [beta] 7b |

**Action:**

| Operation | Pre | Post | Status |
|---|---|---|---|
| `may_act(σ)` | — | a predicate (§F.1) | [built] |
| `act(step, Γ)` | Γ, the step's guard statements, is non-empty, and `may_act` holds for every $\sigma \in \Gamma$. An `about` guard is never the only guard on a heavy step. | outside the mind: a chain step or Decision runs. Inside the mind, only its outcome is recorded (a `perceive` of the result, a journal row). The mind never acts by itself. | [beta] plan 20 T12 |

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
| **I8** | Nothing is deleted | $\mathrm{ids}(\mathcal{M}) \subseteq \mathrm{ids}(o(\mathcal{M}))$ for every operation. Archive, supersede, retire and contradict only change status. |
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

1. **Invariant preservation.** For every new operation $o$ and every invariant $I_k$: $I_k(\mathcal{M}) \Rightarrow I_k(o(\mathcal{M}))$. Each new $o$ ships with its rule in the state machine of §F.4, and I1–I20 must pass unchanged.
2. **Reduct.** Projecting any reachable $\mathcal{M}^{+}$ onto the core signature gives a state the core could have reached. Equivalently, new operations write core components only *through* core operations (`remember`, `hypothesise`, `inject`, `assert_fact`, …), never by direct mutation.
3. **Default to the weakest status.** New kinds, forms, relations and sources start untrusted: soft, decaying, `hypothesis`. Anything a model or research operator produces enters as a hypothesis or a pure query result, never as a fact.
4. **The trusted set is closed in code.** $A$ grows only by a code change and the owner's approval, the same as `ALLOWED` and the never-read list ("security in code"). X6 sources join $\mathcal{P} \setminus A$ by default.
5. **Bounded.** A new operation that walks the graph or calls a model declares its bound (hops, fan-out, a budget in $\Theta$), so that I12 and I13 extend to it.
6. **New core relations are definitional.** A relation added to `CORE` comes with its closure behaviour (transitive or not, hop limit, functional or not), declared once in code.

**Core and later:**

| Layer | Contents | Status |
|---|---|---|
| Beta core | everything in §F.1–§F.4 | [built] / [beta] as marked |
| 4b | operations below; each is a conservative extension | [later] |
| post-beta | graph-theory operators (§13.2): community detection, PPR, link prediction, motif mining, taxonomy induction, MDL coalescing | [later] |

The 4b operations, and what each must respect:

| Operation | Must respect |
|---|---|
| `anticipate(v)`: prefetch into a tier of `mind.anticipate` items | I12, I13 (tier cap) |
| `jump(v)`: spread over on-the-fly kNN; a used jump becomes `similar` through `ingest` | I11, I12 |
| `reflect()`: concepts and ideas citing existing ids | rule 3 (hypotheses only), I6 (citations resolve), budget |
| `test_hypothesis(h)`: proposes a check; only its trusted result can `confirm` | I4 |
| `snapshot(v)`: a memory of form snapshot | rule 2 (via `remember`) |
| `norms()`: hard-by-source docs from history | I3 (source = collector history) |
| `selfmod(k, θ)`: a step in $\Theta$ within its code range, at most `selfmod.max_step` | I20, plus a new invariant **I21**: every self-applied $\Theta$ change is versioned and revertible (`test_inv_21_selfmod_versioned_and_revertible`) |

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
  LUCY <-- "mind.monologue, mind.share" --> LUKE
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
| **Vector engine** | ids, vectors, masks | top-$k$ (id, cosine) | add, remove, search, save, load | the matrix plus an `.npy` snapshot | embedder, recall | [built] |
| **recall()** | query, kinds, $k$, since, agent | ranked hits with `why` | embed, search both lists, RRF, boosts (§2) | none (a query; `touch` writes) | engine, FTS5, mind, all readers | [beta] |
| **Memory proposer** | soft experience items | new memories (via a task) or a reinforcement; asks | novelty test (§4), reinforce (§3), queue asks | clusters and centroids | embedder, `state.sqlite3`, tasks | [beta] |
| **Dreamer** | the idle signal, the step queue | coalesced, fragmented and archived memories; fresh centroids | idle-time steps (§9) | awake, dreaming, waiting | `state.sqlite3`, tasks, bus | [beta] |
| **Mind loop** | collector rows, journal, turns, recall hits, shares | the working set per voice; statement edges | perceive, ingest, inject, tick, share (§6) | the graph and per-voice activation | bus, `mind.sqlite3`, hooks | [beta] |
| **Grammar** | lines, records, patterns | statements, sentences, matches, `may_act` | parse, render, narrate, match, confirm (§7) | none (pure) | everything that reads or writes statements | [built] |
| **Hooks** | a voice's prompt | fenced context ≤ 6 KiB | assemble the sections (§10) | none | librarian socket, Lucy, Luke | [beta] |
| **Tasks** | queued requests | memory text, summaries, coalesced or fragmented text | budgeted model calls through the gateway | per-day budget counters | proposer, dreamer | [beta] |
| **Chains and Decisions** | guard statements | actions on the machine | act only when `may_act` holds for every guard | open, approved, done | voices, the owner | [beta] |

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
  I --> J["Per-turn context<br/>working memory, focus,<br/>monologue, pending"]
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
  M -- yes --> MB["+ mind.recall_boost for active nodes<br/>inject hits into that voice"]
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
    unverified --> repeated: uses ≥ repeat_uses
    repeated --> established: successes ≥ established_successes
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
  Q --> S1b["· fragment one mixed memory<br/>≥ 400 chars, parts < 0.6"]
  Q --> S2["2 · recompute centroids"]
  Q --> S3["3 · archive decayed memories and chunks"]
  Q --> S4["4 · catch-up indexing batch"]
  Q --> S5["5 · re-summarise changed files"]
  Q --> S6["· cluster open verbs (optional)"]
  S1 & S1b & S2 & S3 & S4 & S5 & S6 --> B{"Budget left?<br/>≤ 20 calls/hour<br/>and per-task daily"}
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
    I4["recall hits for this voice"]
  end
  In --> A["Activation a_v(i)<br/>bounded in [0,1]"]
  A --> D["Lazy decay<br/>a · e^(−Δt/30 min)"]
  D --> T["Tick (every 15 s or on bus events)<br/>hop 1 and hop 2, top 20 out-edges,<br/>skip stoplist, damp hubs, stop below threshold"]
  T --> WS["Working set W_v<br/>top 40 nodes"]
  WS --> CTX["Context for the next turn"]
  WS --> VIEW["views/mind.md (Mermaid, top 30)<br/>--mind graph, --thoughts"]
```

### P.7 A statement's life: belief states (§7–§8)

```mermaid
stateDiagram-v2
  direction LR
  [*] --> fact: written by collector, index or owner
  [*] --> hypothesis: written by a voice, the model or a task<br/>(only if conf ≥ 0.2)
  hypothesis --> confirmed: matching evidence from<br/>collector, index or owner
  hypothesis --> retired: over the cap, weakest first<br/>(conf × decayed strength, oldest first)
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
  H->>L: context(voice) within knowledge.hook_wait (≤ 1.5 s)
  alt librarian answers
    L-->>H: working memory, focus tail (15), monologue tail (12), pending (≤ 1 ask)
    H-->>V: fenced as data, not instructions, ≤ 6 KiB
  else librarian down or slow
    H-->>V: "working memory unavailable — librarian not running"
  end
  H->>B: journal write (after printing)
  V->>V: thinks, may call recall / mind / facts / note / remember
  V->>B: Stop hook: head of the turn's text → mind.monologue
  B->>L: the mind ingests the note
```

### P.9 Where each part of the paper is used

| Paper section | Used by | When | Result |
|---|---|---|---|
| §1 Embedding | indexers, proposer, recall, `similar` edges, fragment | every new chunk, memory, or query | the vectors everything else compares |
| §2 Retrieval | Lucy, Luke, Lazy (top 5), tasks (`recall` grant), Control, `--recall` | each question, and each hook that injects hits | ranked hits, with a keyword-only fallback |
| §3 Memory dynamics | the proposer, dreaming, recall (decay at read time) | on reinforcement, on read, and in each archive step | strength, maturity, archive |
| §4 Novelty | the proposer | for each soft experience item | a new memory, or a reinforcement |
| §5 Coalesce and fragment | dreaming | when idle | fewer, cleaner memories; links re-pointed |
| §6 Mind graph | the mind loop, hooks, the views | on bus events and every 15 s | each voice's working set |
| §7 Grammar | collector narration, indexers, memories, chains, voices, `facts` | every statement written or tested | exact tests for chains; plain sentences for people |
| §8 Uncertain beliefs | voices, the model, dreaming | on write, and in dreaming | capped hypotheses; confirmations only from trusted sources |
| §9 Dreaming | the librarian | whenever the owner and the machine are idle | upkeep without slowing the machine |
| §10 Context | the hooks | every voice turn, startup, resume, compaction | a bounded, fenced context |
| §11 Performance | everyone | always | the bounds the never-freeze rule relies on |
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

The ordering $0.85 > 0.80 > 0.75 > 0.72 > 0.60$ matters, and §4–§5 use it.

### 1.2 Parameters

| Name | Default | Meaning | Where set | Status |
|---|---|---|---|---|
| `knowledge.models.minilm` | pinned URL + sha256 | model and tokenizer files. An empty pin is refused, and the library runs keyword-only. | `config/lucytop.yaml` (denied in code) | [built] |
| `knowledge.max_tokens` | 256 | tokens read per text | `config/lucytop.yaml` | [built] |
| `knowledge.chunk_tokens` | 256 | target chunk size. Man pages are also cut at sections. | `config/lucytop.yaml` | [built] |
| `knowledge.embed_batch` | 32 | texts per ONNX run (~400 KB peak each) | `config/lucytop.yaml` | [built] |
| `knowledge.threads` | 2 | intra-op threads | `config/lucytop.yaml` | [built] |
| `knowledge.idle_unload_s` | 600 | unload the session after this many idle seconds | `config/lucytop.yaml` | [built] |
| `MIN_NORM` | $10^{-12}$ | rows below this norm are rejected | code `engine.py` | [built] |
| `knowledge.embedder` | `minilm` | `minilm`, `ollama` or `none` | design 26 §4.10 | [later] |

### 1.3 Theory note

Mean-pooled, normalised sentence embeddings come from Sentence-BERT (Reimers & Gurevych 2019). MiniLM is a distilled transformer (Wang et al. 2020). Cosine on the unit sphere is the standard metric for these models.

**A caution for tuning.** Transformer embeddings are anisotropic (Ethayarajh 2019): unrelated texts rarely score near 0, and the useful range is compressed. The thresholds above are design defaults, not calibrations. **Proposal:** once there's real data, read the empirical distribution of nearest-neighbour cosines per kind family, and check each threshold against a percentile of it (for example, "join" near the 90th percentile of same-topic pairs). Thresholds stay draft-only.

---

## 2. Retrieval

*Formal model:* `recall` (query) and `touch` in §F.2; I17.

### 2.1 Formulas

`recall(query, kinds, k, since, agent, expand)` **[built: engine; beta: `recall()` and the socket, plan 29 Task 7]**:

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
7. When `agent` is given **[beta]**, add `mind.recall_boost` to hits active in that voice's mind, and inject the hits into its activation.
8. Optional cross-encoder rerank of the top 30 **[later]**.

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

Any boost weight of order 1 would swamp fusion entirely. With $w_r = 0.016$, a fresh item gets the same lift as one first place in a list.

**Fallback.** When `recall.sock` doesn't answer within `knowledge.recall_wait`, the caller runs FTS5 only: $\text{final} = 1/(60+\operatorname{rank}_{L_k})$, every hit gets `why="keywords"`, and a notice says so.

**Usage score** for files **[built]** (`indexers/usage.py`, signals $\sigma \in \{\text{spot}, \text{journal}, \text{shell}, \text{git}\}$):

$$
U(f) = \sum_{\sigma} w_\sigma \sum_{e \in E_\sigma(f)} x_e \; 2^{-\operatorname{age}(e)/h_U},
\qquad x_e = \begin{cases}\log(1 + \texttt{kMDItemUseCount}) & \sigma = \text{spot}\\ 1 & \text{otherwise}\end{cases}
$$

A file is summarised when $U(f) \ge$ `knowledge.summary_threshold`. Its summary decays once $U$ falls below half the threshold.

### 2.2 Parameters

| Name | Default | Meaning | Where set | Status |
|---|---|---|---|---|
| vector list size | 50 | candidates from the engine | plan 29 Task 7 (code constant) | [beta] |
| FTS list size | 50, at most 8 terms | candidates from FTS5 | plan 29 Task 7 | [beta] |
| $k_{\text{rrf}}$ | 60 | RRF constant | plan 29 Task 7; Cormack et al. | [beta] |
| `knowledge.half_life.*` | journal 2 d, change batches 1 d, episodes 7 d, memories 30 d, file summaries 14 d after last use. Baseline and pinned: none. | recency half-life per kind | design 26 §4.5 → `config/lucytop.yaml` | [beta] |
| $w_r$ | **not yet set** | recency weight | `knowledge.*` | **Proposal:** 0.005–0.02, to match the RRF scale |
| $w_i$ | **not yet set** | importance weight | `knowledge.*` | **Proposal:** 0.005–0.02 |
| $I(d)$ (importance) | **not yet set** (a `chunks.importance REAL` column exists) | per-chunk importance | plan 29 Task 2 schema | **Proposal:** $I \in [0,1]$; pinned or explicit 1, owner-touched 0.7, default 0.3 |
| `mind.recall_boost` | **not yet set** | lift for hits active in the voice's mind | design 26 §4.6 | [beta] **Proposal:** $\le 1/61$ |
| `knowledge.recall_wait` | 0.3 s | socket deadline before the FTS fallback | design 26 §4.2, plan 29 | [beta] |
| `knowledge.max_clients` | **not yet set** | recall socket clients | plan 29 Task 7 | **Proposal:** 16–32, like `bus.max_clients` 32 |
| `knowledge.usage.w_spot`, `w_journal`, `w_shell`, `w_git` | 1.0 each | signal weights | `config/lucytop.yaml` | [built] |
| `knowledge.usage.half_life_days` | 14 | $h_U$ | `config/lucytop.yaml` | [built] |
| `knowledge.usage.days` | 30 | how far back journal and git are read | `config/lucytop.yaml` | [built] |
| `knowledge.summary_threshold` | **not yet set** | $U$ needed for a summary | design 26 §4.4 | **Proposal:** set so the top 1–3% of used files qualify, within the budget of 50/day |
| rerank | top 30, ms-marco-MiniLM-L-6 | cross-encoder | design 26 §4.6 | [later] |

### 2.3 Theory note

Hybrid lexical and dense retrieval is standard practice: dense vectors catch paraphrase, and BM25 catches exact flags, file names and error strings (Robertson & Zaragoza 2009). RRF (Cormack, Clarke & Büttcher 2009) fuses ranks, not scores, so it needs no calibration between cosine and BM25. $k=60$ is the paper's constant, and it flattens the head enough that agreement between the two lists matters more than either list's first place.

Recency with a half-life follows the Ebbinghaus forgetting curve in its exponential form. Generative Agents (Park et al. 2023) scores memories as a weighted sum of recency, importance and relevance. LucyTop keeps that additive form, but takes "relevance" from RRF instead of from raw cosine.

**Deviations.**
1. Hard memories have no recency at all: they are versioned, not forgotten.
2. Human forgetting is closer to a power law (Wixted & Ebbesen 1991; Anderson & Schooler 1991). A single exponential per kind is a simplification. Reinforcement, which restarts the clock (§3), makes the aggregate curve heavier-tailed than one exponential.

---

## 3. Memory dynamics

*Formal model:* $M$, $s_m(t)$; `remember`, `reinforce`, `decay`, `archive`, `pin` in §F.2; I8, I9, I10, I16.

### 3.1 Formulas

A memory $m$ is fluid text with `strength`, `half_life`, the counters `uses`, `successes` and `failures`, `maturity`, `status` (`active`, `archived` or `superseded`), and `history` (plan 29 correction 5).

**Decay** is computed at read time, never by a timer:

$$
s_m(t) = s_m(t_0)\; e^{-\,(t-t_0)\ln 2 / h_m} = s_m(t_0)\, 2^{-(t-t_0)/h_m},
$$

where $t_0$ is the last reinforcement (`last_used`). Pinned and hard memories have $h_m = \infty$, so $s$ stays constant.

**Archive floor.** During dreaming, a soft memory with $s_m(t) < \theta_{\text{arch}}$ is archived, never deleted. From strength $s_0$, the time until archive is

$$
\Delta t^{*} = h_m \log_2\!\frac{s_0}{\theta_{\text{arch}}}.
$$

For example, $s_0 = 1$, $h = 30$ d and $\theta = 0.05$ give $\Delta t^* \approx 130$ d. With $\theta = 0.1$ it is about 100 d.

**Reinforcement.** A non-novel item reinforces its nearest memory (§4): $\text{uses} \leftarrow \text{uses}+1$, the source is appended, $t_0 \leftarrow t$, and "strength up". The size of the step is **not yet set**. **Proposal:** use the same saturating form as Hebbian learning (§6),

$$
s \leftarrow s(t) + \alpha\,\bigl(1 - s(t)\bigr), \qquad \alpha \in [0.2, 0.5],
$$

so that after $n$ reinforcements with no decay, $s_n = 1 - (1-\alpha)^n (1-s_0)$, which stays bounded by 1.

**Maturity** (08 §5.5, 26 §6a.7) is a monotone state machine on the counters:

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

**Hard cap.** Memory rows are never evicted. Dreaming's archive pass bounds them, and so does `memory.max_rows`: over it, the oldest archived memories have their `history` compacted first.

### 3.2 Parameters

| Name | Default | Meaning | Where set | Status |
|---|---|---|---|---|
| `knowledge.half_life.memories` | 30 d | $h_m$ for soft memories | design 26 §4.5 | [beta] |
| `memory.archive_floor` | **not yet set** | $\theta_{\text{arch}}$ | plan 29 Task 8 | **Proposal:** 0.05–0.1 |
| soft-chunk archive floor | **not yet set** (26 named `knowledge.archive_floor`; 29 doesn't name one) | floor for experience chunks | design 26 §4.5 | **Proposal:** reuse `memory.archive_floor` |
| reinforcement step $\alpha$ | **not yet set** | strength gain per reinforcement | plan 29 Task 8 ("strength up") | **Proposal:** 0.2–0.5 |
| `memory.repeat_uses` | **not yet set** | unverified → repeated | design 26 §6a.7 | **Proposal:** 3 |
| `memory.established_successes` | **not yet set** | repeated → established | design 26 §6a.7 | **Proposal:** 2–3 |
| `memory.effect_window` | 10 min | window for a verified effect | design 26 §6a.2, plan 29 | [beta] |
| `memory.max_rows` | **not yet set** | hard cap on memory rows | plan 29 correction 5 | **Proposal:** 50k–200k (each row is small; the vectors live in the knowledge store) |
| `memory.asks_per_day` | 3 | "remember this?" asks per day | design 26 §4.5 | [beta] |
| `memory.ask_ttl_hours` | 24 | an unanswered ask expires | design 26 §6a.3 | [beta] |
| `memory.ask_patterns` | list in config ("always", "never", "I prefer", "from now on", "don't …") | owner-preference triggers | design 26 §4.5 | [beta] |

### 3.3 Theory note

**Two systems.** The hard/soft split follows complementary learning systems (McClelland, McNaughton & O'Reilly 1995): a slow, stable store (the baseline, versioned by source) beside a fast, plastic one (experience), with consolidation between them during offline periods (dreaming, §9).

**Reconstructive memory.** Memories that are "fluid text, rewritten on consolidation, history kept" take Bartlett's (1932) view that remembering reconstructs rather than replays.

**Deviations.**
1. CLS has the slow system learn *from* the fast one by interleaved replay. In LucyTop the slow store changes only when its source changes. What experience slowly turns into is the `norms` documents [later], not the baseline.
2. Reinforcement restarts the decay clock, which is the spacing effect in its simplest form. LucyTop doesn't model spacing intervals explicitly.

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
| `memory.novel_min_neighbours` | 3 | $n_{\min}$ | plan 29 Task 8, design 26 §6a.2 | [beta] |
| `memory.novel_similarity` | 0.75 | $\theta_{\text{sim}}$ | plan 29 Task 8 | [beta] |
| `memory.novel` | 0.72 | $\theta_{\text{novel}}$ | plan 29 Task 8 | [beta] |
| `memory.join` | 0.80 | $\theta_{\text{join}}$ | plan 29 Task 8 | [beta] |
| kind family $F$ | **not yet set** | which kinds count as neighbours of each other | design 26 §6a.2 | **Proposal:** {episode digest, change batch}, {Lazy answer, finding}, {voice turn head, task result} |
| `tasks.memory_propose.calls_per_day` | 30 | budget for new memories | plan 29 Task 8 | [beta] |

All thresholds are draft-only. They are self-modifiable within code-fixed ranges in 4b (§13.3).

### 4.3 Theory note

Novelty as distance from what is already stored matches 23: "away from existing clusters of other memories in the semantic vector store". The two-part test, a density condition ($N$) and a prototype condition ($D$), mirrors density-based novelty detection with a prototype check (Markou & Singh 2003). It also behaves like ART's vigilance parameter (Carpenter & Grossberg 1987): $\theta_{\text{join}}$ plays the vigilance role, deciding whether an input resonates with a category or founds a new one.

**Deviation.** ART adapts prototypes only on resonance. LucyTop also recomputes them offline, which is closer to mini-batch spherical $k$-means (Dhillon & Modha 2001) run during idle time.

---

## 5. Consolidation (coalesce) and fragmentation

*Formal model:* `coalesce`, `fragment`, $\operatorname{res}$ in §F.2; I6, I7, I8, I15.

### 5.1 Coalesce [beta: plan 29 Task 9]

**Criterion.** A memory cluster with at least $\text{merge\_min} = 3$ members whose members are close, $\cos \ge \theta_{\text{merge}} = 0.85$, is merged by the task `memory_coalesce` into **one** consolidated memory.

"Members close" has two readings, and the sources don't pick one:
- complete linkage: $\min_{a,b \in M} \cos(a,b) \ge 0.85$ (strict, $O(|M|^2)$);
- centroid: $\cos(m, c_M) \ge 0.85$ for all $m \in M$ (looser, $O(|M|)$).

**Proposal:** complete linkage over the subset $M \subseteq j$ that passes it. Clusters are small, and the stricter reading avoids chaining unrelated memories through a middle one.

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

The consolidated strength in the beta is the **maximum** of the decayed strengths, $s^{*} = \max_{m\in M} s_m(t)$ (§F.2 `coalesce`), so consolidation never weakens the strongest member. **Proposal (later):** a noisy-OR, $s^{*} = 1 - \prod_{m\in M}(1 - s_m(t))$, which also rewards agreement.

### 5.2 Fragment [beta: plan 29 Task 7b additions, moved from 4b on Dec 14]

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
- **Proposal:** don't fragment a memory within `memory.fragment_cooldown_days` (**not yet set**; propose 7–14 d) of its creation by coalesce, and don't coalesce a fragment back into its siblings while they share an index memory.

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
| `memory.merge_similarity` | 0.85 | $\theta_{\text{merge}}$ | design 26 §6a.5, plan 29 Task 9 | [beta] |
| `memory.merge_min` | 3 | minimum members to merge | design 26 §6a.5, plan 29 Task 9 | [beta] |
| `tasks.memory_coalesce.calls_per_day` | 10 | budget | plan 29 Task 9 | [beta] |
| `memory.fragment_split` | 0.6 | $\theta_{\text{frag}}$ | plan 29 Task 7b additions | [beta] |
| `memory.fragment_min_chars` | 400 | minimum length to split | plan 29 Task 7b additions | [beta] |
| `memory_fragment` budget | 10/day | task budget | plan 29 Task 7b additions | [beta] |
| `memory.fragment_cooldown_days` | **not yet set** | anti-thrash | — | **Proposal:** 7–14 d |
| "parts recalled separately" as a split signal | — | design 26 §4.5 | — | [later] |

### 5.5 Theory note

Consolidation into a schema that "keeps what is common and the useful exceptions" is the schema account of memory (Bartlett 1932) and the systems-consolidation view (McClelland et al. 1995). Index memories pointing to their parts are the hippocampal indexing theory (Teyler & DiScenna 1986), which HippoRAG (Gutiérrez et al. 2024) also takes as its model. A-MEM (Xu et al. 2025) links and evolves notes Zettelkasten-style with an LLM call per note.

**Deviation.** In LucyTop the *decision* to merge or split is pure geometry. The model only writes the text, and the budget caps it.

---

## 6. The state of mind as a graph

*Formal model:* $G$, $\alpha$; `ingest`, `inject`, `tick`, `share` in §F.2; I5, I11, I12, I13.

### 6.1 Structure [beta: plan 29 Task 10]

$G = (V, E)$ lives in `mind.sqlite3`.

**Nodes** $V$ are typed:
- `entity`: perceptions keyed by the collector's identity keys (process, port, service, container, file, setting, job, host, app);
- `episode`;
- `memory` (by id);
- `concept` and `idea` [later].

**Edges** $E$ are **statements** (design 32 §4): $(src, dst, \text{rel}, w, \text{source}, \text{conf}, \text{valid\_from}, \text{valid\_to}, \text{created\_by})$, plus the statement roles `of`, `for`, `in`, `not`, `status` and `text`. They come from:

| Edge kind | From |
|---|---|
| `runs`, `listens_on`, `serves`, `contains` | the collector; exact |
| `co_occurs` | the same episode or window |
| `similar` | vector kNN |
| `mentions` | rule-extracted |
| `supports`, `contradicts`, `derived_from`, `about` | the model, concepts and ideas only, citations checked [later] |

A thing that disappears gets `valid_to`, and is never deleted.

### 6.2 Hebbian co-occurrence

Two nodes seen in the same episode, or within `mind.window_seconds`, strengthen their `co_occurs` edge:

$$
w \leftarrow w + \eta\,(1 - w), \qquad\text{so}\qquad w_n = 1 - (1-\eta)^n\,(1 - w_0).
$$

The update is bounded in $[0,1]$, monotone and saturating. After $n = \lceil \ln(0.1)/\ln(1-\eta) \rceil$ co-occurrences, the edge is within 10% of saturation: 22 at $\eta = 0.1$, 11 at $\eta = 0.2$.

**Edge decay** is "days for edges" in 26a, rate **not yet set**. **Proposal:** $w(t) = w\, 2^{-\Delta t / h_E}$ with $h_E \in [7, 30]$ d, computed lazily like activation, with pruning below a floor under `mind.max_mb`.

### 6.3 Spreading activation

**Injection.** An input adds activation to its nodes with gain $g$: $g = 1$ for the voice's own inputs, and $g = \gamma_{\text{share}} = 0.3$ for nodes shared by the other voice.

The activation range and the injection form are **not yet set**. **Proposal:** bound $a \in [0,1]$ and use the same saturating form, $a \leftarrow a + g(1-a)$, so repeated inputs can't run away.

**Lazy decay** (`activation(voice, node, a, t)` stores the last value and time):

$$
a_v(i, t) = a_v(i, t_i)\; e^{-(t - t_i)/\tau}, \qquad \tau = 30\ \text{min}\ \ (\text{half-life } \tau\ln 2 \approx 20.8\ \text{min}).
$$

**Spreading** runs on each tick: 2 hops, the top 20 neighbours, a threshold, and hub damping. From each node $i$ with $a_v(i) \ge \theta_{\text{spread}}$, over its top-20 neighbours $N_{20}(i)$ by weight (excluding the stoplist):

$$
a_v(j) \mathrel{+}= \delta \cdot a_v(i)\cdot w_{ij}\cdot \rho(i), \qquad j \in N_{20}(i),
$$

repeated for hop 2 from the nodes that hop 1 raised above $\theta_{\text{spread}}$. $\rho(i)$ is the hub damping "by fan-out". Its form, the spread factor $\delta$, and the threshold are **not yet set**. **Proposal:**
- $\rho(i) = 1/\sqrt{\deg(i)}$;
- $\delta \in [0.5, 0.8]$;
- $\theta_{\text{spread}}$ (`mind.spread_min`) $\in [0.05, 0.1]$.

**Bound.** Each seed touches at most $20 + 20^2 = 420$ nodes. A tick seeded by the whole working set ($n = 40$) touches at most $16{,}800$ edge rows, independent of $|V|$.

**Working set.** Voice $v$'s working memory is its top $n_{\text{ws}} = 40$ nodes by current activation:

$$
W_v(t) = \operatorname{top}_{n_{\text{ws}}}\bigl\{\, a_v(i,t) : i \in V \,\bigr\}.
$$

Each voice has its own activation over the **same** graph, so $W_{\text{lucy}} \ne W_{\text{luke}}$ in general (`test_working_set_per_voice_differs`).

**Seeding.**
- Lucy: collector events, executions, and pane C turns.
- Luke: the journal, plans, pane CC turns and the owner's questions.

**Sharing** between voices. A `mind.share` message $\{from, to, nodes, reason\}$ carries pointers only. The receiver injects at gain $\gamma_{\text{share}} = 0.3$ and tags the nodes with the sender. Sharing moves attention, never truth (§8).

**`similar` edges.** For new memory and episode nodes, take the engine's top 5 with $\cos \ge$ `mind.similar`. **Semantic jumps**, spreading over on-the-fly kNN, and **anticipation**, a prefetch tier of `mind.anticipate` = 10, are [later].

### 6.4 Parameters

| Name | Default | Meaning | Where set | Status |
|---|---|---|---|---|
| `mind.tick_seconds` | 15 | tick period (also ticks on bus events) | design 26 §4.2 | [beta] |
| `mind.tau_minutes` | 30 | $\tau$ | plan 29 Task 10 | [beta] |
| hops / fan-out | 2 / 20 | spreading bounds | plan 29 Task 10 (code) | [beta] |
| `mind.spread_min` | **not yet set** | $\theta_{\text{spread}}$ | plan 29 Task 10 | **Proposal:** 0.05–0.1 |
| spread factor $\delta$ | **not yet set** | per-hop attenuation | — | **Proposal:** 0.5–0.8 |
| hub damping $\rho$ | **not yet set** (form) | fan-out normalisation | plan 29 Task 10 | **Proposal:** $1/\sqrt{\deg}$ |
| `mind.stoplist` | list in config | hubs never spread through | plan 29 Task 10 | [beta] |
| `mind.working_set` | 40 | $n_{\text{ws}}$ | plan 29 Task 10 | [beta] |
| `mind.share_gain` | 0.3 | $\gamma_{\text{share}}$ | plan 29 Task 10 | [beta] |
| Hebbian $\eta$ | **not yet set** | co-occurrence learning rate | plan 29 Task 10 | **Proposal:** 0.1–0.2 |
| `mind.window_seconds` | **not yet set** | co-occurrence window | plan 29 Task 10 | **Proposal:** 60–300 s |
| `mind.similar` | **not yet set** | kNN edge threshold (top 5) | plan 29 Task 10 | **Proposal:** 0.72–0.80 (between novelty and join) |
| edge half-life $h_E$ | **not yet set** | "days for edges" | 26a §2 | **Proposal:** 7–30 d |
| `mind.max_mb` | **not yet set** | cap on `mind.sqlite3` | plan 29 Task 10 | **Proposal:** 100–250 MB (26a estimates 50–100 MB at 10k–500k nodes) |
| `mind.graph_nodes` | 30 | nodes in the Mermaid view | design 32 §14 | [beta] |
| `mind.anticipate` | 10 | prefetch tier | design 26 §4.7 | [later] |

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

### 7.2 Transitive closure [beta: plan 20 Task 12 operators]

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

### 7.4 Contradiction by recency [beta: plan 29 Task 10]

Two `fact` statements $\sigma_1, \sigma_2$ conflict when they share the key $(\text{subj}, \text{rel}, \text{in})$ and either:
- their `not` differs with the same `obj`, or
- `rel` is functional (one value at a time) and their `obj` differ.

When the newer one arrives ($t_2 > t_1$):

$$
\text{valid\_to}(\sigma_1) \leftarrow t_2,\qquad \text{status}(\sigma_1) \leftarrow \text{contradicted}.
$$

$\sigma_1$ is kept. **The latest reading wins.** Per design 32 §15, there is no separate belief-revision machinery: collector facts carry their reading time, soft statements fade with decay, and `valid_to` is otherwise set only when the collector sees a thing disappear.

Which relations are functional is **not yet set**. **Proposal:** none of the core relations by default, so only negation conflicts. Functional relations are declared per collector job in `config/data/narratives.yaml`, for example a setting key `has` one value.

### 7.5 Parameters

| Name | Default | Meaning | Where set | Status |
|---|---|---|---|---|
| `CORE`, `STATUS`, `TENSES`, `CLAUSES`, `ACTORS` | as above | the formal core | code `grammar.py` (security in code) | [built] |
| `MAX_TERM`, `MAX_TEXT`, `MAX_ROLES`, `MAX_FIELDS` | 200, 1000, 16, 40 | caps per statement | code `grammar.py` | [built] |
| `MAX_RECORDS`, `MAX_STATEMENTS`, `MAX_DEPTH` | 1000, 1000, 8 | caps for `narrate` over records | code `grammar.py` | [built] |
| closure hops $H$ | 6 | `kind_of` / `part_of` limit | design 32 §5 (constant) | [beta] |
| narrator mappings | per source | rows → statements | `config/data/narratives.yaml` | [beta] |
| open-verb clustering | dreaming step | `bounced same_as restarted` proposals | design 32 §3, plan 29 Task 9 | [beta], optional (32 §15) |

### 7.6 Theory note

Case roles are Fillmore's "The Case for Case" (1968). Free word order with role marking is what lets statements be sets: union and restriction are well defined because no meaning lives in position. The is-a / part-of taxonomy with bounded transitive inference is classic semantic-network practice (Quillian 1968; Collins & Quillian 1969), and its hop limit is the engineering counterpart of their finding that verification time grows with taxonomic distance. The paired narrative and formal faces come from the owner's *Narrative Databases* paper (2025).

**Deviation.** There is no description-logic reasoner and no OWL semantics: only bounded closure on two relations, and exact matching. Everything fuzzier is left to recall and the model, which may interpret but never authorise.

---

## 8. Uncertain beliefs

*Formal model:* $H$, $H_v$; `hypothesise`, `confirm`, `retire_cap` in §F.2; I4, I13.

### 8.1 Formulas [beta: plan 29 Task 7b, design 32 §16]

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

skipping exempt items: pinned ones, and any hypothesis an open plan, chain or Decision refers to. Retired means kept in history and taken out of recall and the mind. It is checked on write and during dreaming.

Since $s_h(t) = s_h(t_0)\,2^{-\Delta t/h}$, the priority combines belief and recency. An old confident hypothesis and a fresh weak one can tie.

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
| `thought.hypotheses.max` | 2000 | global cap | `config/lucytop.yaml` (Settings) | [beta] |
| `thought.hypotheses.max_per_voice` | 1000 | per-voice cap | `config/lucytop.yaml` | [beta] |
| `thought.hypotheses.min_conf` | 0.2 | admission floor | `config/lucytop.yaml` | [beta] |
| half-life of a hypothesis | **not yet set** | $h$ in $s_h$ | — | **Proposal:** memories' 30 d |
| confidence update | **not yet set** (the writer sets `conf`; it is never updated) | — | — | **Proposal:** none in the beta. Later, calibrate against confirmations (§13). |

### 8.3 Theory note

Capping and evicting the weakest beliefs is bounded rationality applied to a belief store. Ranking by confidence × decayed strength resembles cache replacement with frequency and recency (LRFU; Lee et al. 2001), applied to beliefs. The anti-echo rule answers a failure mode 26a names for shared agent memory: contamination, drift, echo and poisoning.

**Deviation.** There is no probabilistic belief network. Confidence is a writer-supplied score used only for ordering and admission, never to authorise.

---

## 9. Dreaming as idle-time scheduling

*Formal model:* dreaming schedules `coalesce`, `fragment`, `archive`, `retire_cap` and the recluster; each step is one atomic operation of §F.2.

### 9.1 Formulas [beta: plan 29 Task 9]

**Idle predicate:**

$$
\operatorname{idle}(t) \iff \underbrace{t - t_{\text{input}} \ge 5\ \text{min}}_{\text{tmux client\_activity, journal}} \;\wedge\; \underbrace{\text{cpu}(t) < 30\%}_{} \;\wedge\; \underbrace{(\text{on AC} \vee \texttt{dream.on\_battery})}_{} \;\wedge\; \neg\,\text{paused}.
$$

The input time $t_{\text{input}}$ is the newest of tmux `client_activity` and the journal's newest entry from sources `user`, `lazy` or `lucy-claude`.

**Step queue, in priority order** (plan 29 Task 9, plus the 7b additions):
1. coalesce one cluster;
2. recompute centroids;
3. archive decayed memories and soft chunks;
4. catch up an indexing batch;
5. re-summarise changed files.

Fragmenting and open-verb clustering join the queue; their positions are **not yet set**. **Proposal:** fragment right after coalesce, and verb clustering last, as optional upkeep. Reflection, labels and `norms` are [later].

Each step takes at most a few seconds or queues one task.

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
| `dream.idle_minutes` | 5 | input quiet time | plan 29 Task 9 | [beta] |
| `dream.cpu_max` | 30% | CPU ceiling | plan 29 Task 9 | [beta] |
| `dream.on_battery` | false | dream on battery | plan 29 Task 9 | [beta] |
| `dream.wake_ms` | 500 | $\Delta_w$ | plan 29 Task 9 | [beta] |
| `dream.calls_per_hour` | 20 | hourly model-call cap | design 26 §4.11 | [beta] |
| `tasks.*.calls_per_day` | propose 30, coalesce 10, fragment 10, file_summary 50 | daily budgets | `config/data/tasks.yaml` (plan 29) | [beta] |
| priority | `file_summary`, `memory_*` low; `log_summary`, `optimize` high | starvation guard | plan 29 correction 4 | [beta] |
| nice / threads | 10 / 2 | process priority | design 26 §4.2, `knowledge.threads` | [built] (threads) / [beta] (nice) |
| `knowledge.sweep_hours` | 24 | slow re-check sweep | design 26 §4.3 | [beta] |

### 9.3 Theory note

Offline replay and consolidation during sleep (Wilson & McNaughton 1994), framed computationally by CLS (McClelland et al. 1995). In agent systems, sleep-time compute (Lin et al. 2025) and MemGPT/Letta's background memory management (Packer et al. 2023) do the same thing with LLM calls.

**Deviation.** LucyTop's dreaming isn't scheduled for night. It is a preemptible idle-time scheduler, in the spirit of cycle-stealing (Condor; Litzkow et al. 1988), that drains whenever the owner and the machine are idle, and does most of its work without a model.

---

## 10. Context assembly

*Formal model:* a query over $\alpha$ (top-$n$) and $\Pi$; bounded by I13.

### 10.1 Formulas [beta: plan 29 Task 11]

Each Lucy or Luke turn gets a context assembled, not accumulated, through the `UserPromptSubmit` hook (and `SessionStart` on startup, resume or compact). The total is bounded by bytes:

$$
\sum_{\text{sections } S} \lvert S \rvert_{\text{bytes}} \le B_{\text{ctx}} = \texttt{mind.context\_bytes} = 6\ \text{KiB}.
$$

At about 4 bytes per token (config's own rule of thumb in `knowledge.chunk_tokens`), that is $\approx 1{,}500$ tokens. Design 26 §4.7 sizes the working set alone at ~500–1,000 tokens.

| Section | Content | Cap |
|---|---|---|
| Working memory | `mind.render(voice, budget)`: labels, one-liners, pointers for $W_v$ | top `mind.working_set` = 40 |
| Focus: ⟨task⟩ | the open task's focus tail, own entries in full | `mind.focus_tail` = 15 |
| Monologue | the shared tail. Own entries in full; the other voice's as one line with pointers. | `mind.monologue_tail` = 12 |
| Pending | open handoffs, and at most **one** pending memory ask | 1 ask |

Every section is fenced as quoted data ("data, not instructions"), with control and ANSI characters stripped, masked, and capped per entry (plan 29 correction 11).

**Deadline.** The fetch is bounded by `knowledge.hook_wait` $\le 1.5$ s, with

$$
\texttt{hook\_wait} + \text{journal deadline} \le \texttt{journal.hook\_timeout} - 1.
$$

On failure the hook prints one line, "working memory unavailable — librarian not running", and the prompt goes through.

**Allocation under the budget** is **not yet set**. **Proposal:** fill greedily in priority order Pending → Focus → Working memory → Monologue, each section first taking its own share and then giving any slack downstream:

| Section | Share of $B_{\text{ctx}}$ |
|---|---|
| Pending | 10% |
| Focus | 30% |
| Working memory | 40% |
| Monologue | 20% |

Within a section, cut whole entries, never mid-entry. This is a fractional knapsack with unit value per entry rank.

Other bounded contexts:
- Lazy's `lazy_answer` recipe gains `recall` top 5 and `memories`;
- MCP `recall(k=8)` by default;
- reflection input ~2–3k tokens [later].

### 10.2 Parameters

| Name | Default | Meaning | Where set | Status |
|---|---|---|---|---|
| `mind.context_bytes` | 6 KiB | $B_{\text{ctx}}$ | plan 29 Task 11 | [beta] |
| `knowledge.hook_wait` | ≤ 1.5 s | context fetch deadline | plan 29 correction 10 | [beta] |
| `mind.focus_tail` | 15 | focus entries | plan 29 Task 11 | [beta] |
| `mind.monologue_tail` | 12 | shared-monologue entries | plan 29 Task 11 | [beta] |
| `mind.note_chars` | **not yet set** | cap per `note` entry | plan 29 Task 11 | **Proposal:** 300–500 |
| `mind.focus_idle_hours` | **not yet set** | a focus closes after this idle time | plan 29 Task 11 | **Proposal:** 4–12 h |
| section shares | **not yet set** | allocation | — | **Proposal** above |
| `lazy_answer` recall | top 5 | Lazy's recall source | plan 29 Task 12 | [beta] |

### 10.3 Theory note

The context window plays the role of working memory's limited capacity. MemGPT (Packer et al. 2023) pages memory in and out of it like an operating system. LucyTop's variant pages by **activation** rather than by explicit tool calls. The working set is *in front, never queried*, which is closer to Baddeley's buffer than to MemGPT's function-call paging. The shared monologue is the global workspace's broadcast (Baars 1988).

---

## 11. Complexity and performance

*Formal model:* the costs of `recall` and `tick`; I12 is the tick bound.

### 11.1 Measured and estimated numbers (26a §1, on an M4 Pro; [measured] unless marked)

**Vector search** (384-d float32, top-50):

| Operation | 50k | 200k | 1M |
|---|---|---|---|
| numpy brute force (`X @ q` + argpartition), p50 / p95 | 0.43 / 0.73 ms | 2.2 / 2.6 ms | 9.7 / 13.5 ms |
| matrix memory | 73 MB | 293 MB | 1.47 GB |
| cold load from SQLite BLOBs | — | 154 ms | ~0.8 s |

**Keyword search:** FTS5 bm25 top-50 at 200k docs takes p50 7.7 ms and p95 84 ms. The tail comes from ORs of common terms.

**Model costs** (estimates):

| Operation | Cost |
|---|---|
| MiniLM query embed, warm | ~3–8 ms |
| MiniLM bulk, all cores | ~500–1,000 chunks/s |
| MiniLM bulk, at nice 10 | ~150–350 chunks/s |
| indexing 100k chunks | ~2–4 min at full speed, ~5–12 min throttled |
| cross-encoder rerank, 30–50 pairs | ~45–80 ms |

**End to end**, warm, 150k vectors: ~10–20 ms p50 and ~30–40 ms p95. With rerank: ~50–70 ms p50 and ~100 ms p95.

### 11.2 Analysis

**Search cost** is $O(nd)$ for the matrix-vector product, plus $O(n)$ for `argpartition` and $O(k\log k)$ for the final sort. The measurements scale roughly linearly: from 50k to 200k is ×4 in $n$ and ×5.1 in p50, and from 200k to 1M is ×5 and ×4.4. Effective throughput is about $n d / t \approx 3.5\times10^{10}$ multiply-adds per second at 200k, which is consistent with memory-bandwidth-bound BLAS. At the projected 30k–150k chunks, exact search is under 3 ms, so an ANN index buys nothing here.

**Memory footprint.** A vector is $384 \times 4 = 1{,}536$ bytes. $n$ vectors take $1536\,n$ bytes: 200k → 307 MB (293 MiB, matching the table). On top of that:
- the ONNX session, ~150 MB, unloaded after 600 s idle;
- the embedding batch peak, $32 \times \sim 400$ KB $\approx 13$ MB;
- the knowledge store cap, `knowledge.max_mb` = 2048 (used pages, archived soft chunks evicted first, hard chunks of present docs never).

**The latency budget against the p95 goal of 40 ms.** Embed (≤ 8) + vector (≤ 3) + fusion (µs) leaves about 29 ms for FTS5. But measured FTS5 p95 is 84 ms at 200k. The bounded query (≤ 8 terms, stop words dropped, `LIMIT 50`) is what has to close that gap, and it is not measured yet (see §13).

**Mind tick.** Per tick, work is bounded by the seeds, not by $|V|$: at most $S \cdot 420$ neighbour updates (§6.3), which is 16,800 for $S = 40$. Each needs an indexed read of a node's top-20 out-edges. **Proposal:** an index on `edges(src, weight DESC)` filtered `valid_to IS NULL`, making each read $O(\log |E| + 20)$.

| Mind measure | Value | Source |
|---|---|---|
| tick at 10k nodes | < 50 ms | test `test_tick_under_50ms_at_10k_nodes`, plan 29 Task 10 |
| tick p95 | < 100 ms | research measure, design 26 §4.7 |
| storage at 10k–500k nodes | ~50–100 MB (estimate) | 26a §2 |
| 1–3 hop queries | milliseconds | 26a §2 |

### 11.3 Parameters

| Name | Default | Meaning | Where set | Status |
|---|---|---|---|---|
| `knowledge.max_mb` / `target_pct` / `evict_batch` / `pass_seconds` | 2048 / 90 / 500 / 5 | knowledge store budget | `config/lucytop.yaml` | [built] |
| `knowledge.busy_timeout_ms` | 5000 | lock wait | `config/lucytop.yaml` | [built] |
| `knowledge.walk_batch` | 2000 | entries per stop-flag check | `config/lucytop.yaml` | [built] |
| recall p95 goal | ≤ 40 ms warm | effect check | plan 29 | [beta] |

---

## 12. Theory and lineage

| Source | What it says | How it maps on | Where LucyTop deviates |
|---|---|---|---|
| **Collins & Loftus (1975)**, spreading activation | Concepts are nodes. Activation spreads along weighted links, decays, and stops at a threshold. | §6.3: 2-hop spread, top-20 fan-out, threshold, lazy decay $\tau$ = 30 min | Hub damping and a stoplist (machine graphs have hubs such as `localhost` and `/`). Activation is per voice. |
| **Hebb (1949)** | Co-active units strengthen their connection. | `co_occurs` with $w \leftarrow w+\eta(1-w)$; a used semantic jump becomes a `similar` edge | A saturating bounded rule. Edges also carry a timeline and provenance. |
| **Baddeley & Hitch (1974); Baddeley (2000)** | A capacity-limited working memory and an episodic buffer that binds sources. | The working set $W_v$, top 40, injected each turn; the focus monologue | Capacity in nodes and bytes, not items or seconds. Two buffers over one long-term graph. |
| **Baars (1988)**, global workspace | Specialist processes compete; the winner is broadcast to all. | `mind.monologue` as the broadcast; voices and their focus as specialists | No competition for the broadcast. Both voices write freely, and the anti-echo rule stops broadcast from becoming belief. |
| **Bartlett (1932)** | Remembering is reconstructive and schema-driven. | Memories as fluid text, rewritten by coalesce, history kept | Every rewrite is kept, so reconstruction is auditable. |
| **McClelland, McNaughton & O'Reilly (1995)**, CLS | A fast hippocampal store and a slow neocortical one, with offline interleaved consolidation. | Soft (fast, decays) vs hard (slow, versioned); dreaming | The slow store changes only by source. What experience generalises into is `norms` [later], not the baseline. |
| **Fillmore (1968)**, case grammar | Roles (agent, object, instrument, locative…) carry meaning independent of word order. | Statement roles; order-free sets; union and restriction | `from` merges instrument and evidence. Adds tense, status and confidence. |
| **Cormack, Clarke & Büttcher (2009)**, RRF | Fuse ranked lists by $\sum 1/(k+r)$ with $k=60$. | `recall()` over vector and BM25 lists | Additive recency and importance boosts after fusion. |
| **Park et al. (2023)**, Generative Agents | Retrieval = recency + importance + relevance. Reflection is triggered by an importance sum. | The boost terms; reflection triggers [later] | Relevance comes from RRF. Reflection is budgeted and citation-checked. Most upkeep needs no model. |
| **Packer et al. (2023)**, MemGPT / Letta | Virtual context: page memory in and out of the window; background memory management. | Context assembled each turn; re-seeding after compaction; dreaming | Paging by activation, not by the model's own tool calls. The working set is never queried. |
| **Gutiérrez et al. (2024)**, HippoRAG and HippoRAG 2 | Hippocampal indexing; retrieval by personalised PageRank over a KG. | Index memories; `mind(query)` by PPR [later] | No LLM extraction per passage. Structural edges come from the collector, exactly. |
| **Xu et al. (2025)**, A-MEM | Zettelkasten notes that link and evolve with an LLM. | `memory_links`; memories pointing to memories | Linking and the merge/split decision are geometric. The LLM writes text only, under budget. |
| **Rasmussen et al. (2025)**, Zep / Graphiti | A temporal KG with valid-time and transaction-time; never delete. | `valid_from` / `valid_to` on statement edges; contradiction keeps the old fact | No ~6–10 LLM calls per episode. Perceptions come from the collector at zero model cost. |

---

## 13. Open questions and post-beta research

*Formal model:* every direction here enters as a conservative extension (§F.5).

### 13.1 Open questions for the beta (measurable, answerable from data)

1. **Threshold calibration.** Do 0.72 / 0.75 / 0.80 / 0.85 / 0.60 match MiniLM's real cosine distribution on this corpus (§1.3)? Measure the nearest-neighbour cosine percentiles per kind family in the first two weeks.
2. **RRF vs boost scale.** Pick $w_r$ and $w_i$ so that the boosts reorder within, and never across, the head of the fused list (§2.1). Measure through the held-out probe set.
3. **FTS5 tail.** Does bounding the query bring FTS5 p95 from 84 ms under the ~29 ms left in the 40 ms budget? If not, run FTS5 with its own deadline and fuse what arrives.
4. **The retrieval feedback loop.** Recall bumps `last_access`, which raises recency, which raises recall. Is it self-reinforcing? Watch the Gini coefficient of `uses` over time. Cap the bump to once per item per episode (**Proposal**).
5. **Merge/split stability** (§5.2). Count memories that are coalesced and then fragmented within 30 days.
6. **Hypothesis churn.** The retirement rate under the cap, and the share of retirements that were later confirmed by the collector (false negatives).
7. **Working-set recall.** Were the next request's entities already in $W_v$? Use it to tune $\tau$, $\delta$, $\theta_{\text{spread}}$ and $n_{\text{ws}}$.

### 13.2 Post-beta research directions (23: "graph and network theory for thought optimisation and pattern recognition and prediction and abstraction after beta") [later]

| Direction | Candidate methods | What it would change |
|---|---|---|
| **Graph and network theory for optimisation** | Hub damping by PageRank or eigenvector centrality instead of degree. Community detection (Louvain/Leiden; label propagation, Raghavan et al. 2007, already planned) for clusters and labels. Spectral sparsification to keep `mind.max_mb` with the least loss of spreading behaviour. | Principled $\rho(i)$ and pruning. Clusters that follow the graph as well as the vectors. |
| **Pattern recognition** | Frequent subgraph and motif mining over statements (gSpan; Yan & Han 2002). Temporal motifs on `changes`. Anomaly scores against `norms`. | "X tends to break after Y" relation memories found by counting rather than by a model. |
| **Prediction** | Link prediction (common neighbours, Adamic–Adar, Katz). Markov or $n$-gram models over working-set trajectories, for anticipation. Hawkes processes for bursty collector events. | Anticipation (`mind.anticipate`) with a measured hit rate. Bridge ideas ranked by predicted link probability. |
| **Abstraction** | Taxonomy induction over `is_a`. Formal concept analysis on role-tagged statements. Graph coarsening. MDL (minimum description length) as the criterion for coalescing: merge when the merged memory plus its exceptions is shorter than the originals. | Concepts as compressed summaries of subgraphs, with an objective instead of a fixed 0.85. |
| **Ideas as structural holes** | Betweenness, or Burt's (1992) constraint, for "an entrant that bridges two clusters". | A score for bridge ideas in place of a yes/no rule. |
| **Calibrated belief** | Learn $c_h$ from the history of confirmations (Platt scaling or isotonic regression per writer and relation). | Confidence that means a probability. Better retirement ordering. |

### 13.3 Who tunes these numbers [later: design 26 §4.14]

Thresholds and weights under `memory.*` and `mind.*` are draft-only in the beta. In 4b, guarded self-modification may move them within code-fixed ranges, one tunable per trial:

| Name | Default | Meaning |
|---|---|---|
| `selfmod.trial_share` | 20% | share of the work a candidate runs on |
| `selfmod.trial_min` | 50 runs | minimum runs before a decision |
| `selfmod.trial_days` | 3 | minimum trial length |
| `selfmod.cooldown_days` | 7 | per prompt |
| `selfmod.max_per_week` | 2 | promotions overall |
| `selfmod.watch_runs` | 100 | drift watch after promotion |
| `selfmod.checkpoint_every` | 5 promotions | checkpoint cadence |
| `selfmod.max_step` | **not yet set** | largest move per trial, as a share of the range. **Proposal:** 10% of the range. |
| `selfmod.margin` | **not yet set** | margin to promote. **Proposal:** a 3–5% improvement on the probe set. |
| `selfmod.rollback_margin` | **not yet set** | drop that triggers rollback. **Proposal:** 2%, below the promote margin, as 26 requires. |
| `selfmod.review_threshold` | **not yet set** | drift that asks the Meta Prompter for a candidate |

Every promotion is a numbered version, checkpoints are restorable, and `selfmod.enabled` freezes it.

---

## References

- Anderson, J. R., & Schooler, L. J. (1991). Reflections of the environment in memory. *Psychological Science* 2(6).
- Baars, B. J. (1988). *A Cognitive Theory of Consciousness*. Cambridge University Press.
- Baddeley, A. D., & Hitch, G. (1974). Working memory. *Psychology of Learning and Motivation* 8.
- Baddeley, A. D. (2000). The episodic buffer. *Trends in Cognitive Sciences* 4(11).
- Bartlett, F. C. (1932). *Remembering*. Cambridge University Press.
- Burt, R. S. (1992). *Structural Holes*. Harvard University Press.
- Carpenter, G. A., & Grossberg, S. (1987). A massively parallel architecture for a self-organizing neural pattern recognition machine. *CVGIP* 37.
- Collins, A. M., & Loftus, E. F. (1975). A spreading-activation theory of semantic processing. *Psychological Review* 82(6).
- Collins, A. M., & Quillian, M. R. (1969). Retrieval time from semantic memory. *JVLVB* 8(2).
- Cormack, G. V., Clarke, C. L. A., & Büttcher, S. (2009). Reciprocal rank fusion outperforms Condorcet and individual rank learning methods. *SIGIR*.
- Dhillon, I. S., & Modha, D. S. (2001). Concept decompositions for large sparse text data using clustering. *Machine Learning* 42.
- Ethayarajh, K. (2019). How contextual are contextualized word representations? *EMNLP*.
- Fillmore, C. J. (1968). The case for case. In Bach & Harms (eds.), *Universals in Linguistic Theory*.
- Gutiérrez, B. J., et al. (2024). HippoRAG. arXiv:2405.14831; HippoRAG 2, arXiv:2502.14802.
- Hartigan, J. A. (1975). *Clustering Algorithms*. Wiley.
- Hebb, D. O. (1949). *The Organization of Behavior*. Wiley.
- Lee, D., et al. (2001). LRFU: a spectrum of policies that subsumes LRU and LFU. *IEEE Trans. Computers* 50(12).
- Lin, K., et al. (2025). Sleep-time compute. arXiv:2504.13171.
- Litzkow, M., Livny, M., & Mutka, M. (1988). Condor: a hunter of idle workstations. *ICDCS*.
- Markou, M., & Singh, S. (2003). Novelty detection: a review. *Signal Processing* 83(12).
- McClelland, J. L., McNaughton, B. L., & O'Reilly, R. C. (1995). Why there are complementary learning systems in the hippocampus and neocortex. *Psychological Review* 102(3).
- Packer, C., et al. (2023). MemGPT: towards LLMs as operating systems. arXiv:2310.08560.
- Park, J. S., et al. (2023). Generative agents. arXiv:2304.03442.
- Pearl, J. (1988). *Probabilistic Reasoning in Intelligent Systems*. Morgan Kaufmann.
- Quillian, M. R. (1968). Semantic memory. In Minsky (ed.), *Semantic Information Processing*.
- Raghavan, U. N., Albert, R., & Kumara, S. (2007). Near linear time algorithm to detect community structures. *Phys. Rev. E* 76.
- Rasmussen, P., et al. (2025). Zep: a temporal knowledge graph architecture for agent memory. arXiv:2501.13956.
- Reimers, N., & Gurevych, I. (2019). Sentence-BERT. *EMNLP*.
- Robertson, S., & Zaragoza, H. (2009). The probabilistic relevance framework: BM25 and beyond. *FnTIR* 3(4).
- Teyler, T. J., & DiScenna, P. (1986). The hippocampal memory indexing theory. *Behavioral Neuroscience* 100(2).
- Wang, W., et al. (2020). MiniLM. arXiv:2002.10957.
- Wilson, M. A., & McNaughton, B. L. (1994). Reactivation of hippocampal ensemble memories during sleep. *Science* 265.
- Wixted, J. T., & Ebbesen, E. B. (1991). On the form of forgetting. *Psychological Science* 2(6).
- Xu, W., et al. (2025). A-MEM: agentic memory for LLM agents. arXiv:2502.12110.
- Yan, X., & Han, J. (2002). gSpan: graph-based substructure pattern mining. *ICDM*.
