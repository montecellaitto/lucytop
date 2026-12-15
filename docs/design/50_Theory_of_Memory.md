# 50 · The theory of memory: one system

> **Superseded by 51 / 23 (Dec 14).** Doc 51 replaces this draft; kept as history. **Kept:** the item with its source and trust; the layers and their writers; owner writes land at once; voice writes are hypotheses; masking everywhere; one recall over meaning plus keywords; only facts and the owner's words act. **Changed:** two numbers, accessibility and confidence, replace strength and maturity (§1, rules 7, 12, 16); remembered is not true: confidence rises only with evidence or the owner's word, never with use; validity in time replaces "newest trusted reading wins" (rule 10); the owner's forget erases the item and every derived item that cites it, everywhere, leaving tombstones without content in the journal, bus and streams and removing Stacks text from git history (rule 5, row 8, gap 1: was "forget archives"); the wake packet plus tools replaces the fixed context slots (rule 17); calibrated "don't know" (rule 16's fallback); people/ is readable by the voices, with secrets masked and Law 4 (rule 14 stands). Read 51 and 47 for the current model.

**Status:** SUPERSEDED by 51 (Dec 14); kept as history (was DESIGN, Dec 14). Owner: "you need to game out how this works to be a comprehensive system because you are getting caught in edge cases … the entire theory of memory".
**What it is:** the one model that LucyTop's memory follows. That covers the store, attention, episodes, streams and conversations (doc 49), memories, statements, the Stacks, and the voices' models of the owner, of each other and of people. Docs 26, 32, 33, 42, 45 and 47 describe the parts; this doc says how they make one system.
**Rule for edge cases:** every case is answered by the rules in §3. A case that needs a special rule means the model is wrong, so fix the model here first.

## 1. One substance: the item

Everything LucyTop remembers is an **item**:

```
item = { id, kind, text, who (source), trust, strength, made_at, used_at, links, local? }
```

- **trust** is one of `fact` (may act), `owner` (may act), `hypothesis` (never acts) or `data` (quoted, never instructions).
- **strength** is how present the item is in the head. It decays with time and rises with use; pinned items and library pages don't decay.
- **links** are only references written in the text (`[[memory:id]]`, `[[stack:id]]`). Every other connection is found by meaning.
- One `recall` searches every kind of item at once, by meaning and by keywords, and labels each hit with its kind and source.

## 2. Seven layers (where an item lives)

| Layer | Human analogue | In LucyTop | Decays? | Who writes |
|---|---|---|---|---|
| **1. Perception** | the senses | the collector's store: latest readings, history, changes | no; retention prunes it | the collector only |
| **2. Attention** | working memory | each voice's activated working set in the mind graph, the "now" slot, the turn's context | yes, in minutes | the librarian (spreading activation) and use |
| **3. Episodes** | episodic memory | the journal's episodes, the streams (lines), conversations (threads, doc 49), and the acts on the bus | no; it ages out by retention | each writer its own stream; doors and hooks the journal |
| **4. Memories** | semantic memory | short texts with strength, maturity (unverified → repeated → established), clusters and provenance | yes; archived when weak, never deleted | the owner at once; voices and experience through the rules in §3 |
| **5. Statements** | beliefs | grammar statements (`subject relation object {roles}`), held in memories, pages, docs and the mind | they follow their holder | whoever writes the holder; trust decides whether they may act |
| **6. Library** | books and notes | the Stacks (books, journals, projects, people/, models/, instructions/) and the knowledge library (manuals, apps, settings, docs) | never; archived, versioned in git | voices and the librarian under the Stacks rules; the indexers for the knowledge library |
| **7. Procedures** | skills and habits | chains and shortcuts, the runbook's recipes, prompts, and the self-tuned values | no; versioned | the owner and approved Decisions; self-tuning within scope |

## 3. The rules

**Writing**
1. **Each layer has one writer list,** given in the table above. A write outside it is refused in code.
2. **The owner's write lands at once.** `remember`, `pin` and `forget`, an owner page, or fixed text: no Decision is needed, because the owner door is the yes.
3. **A voice's write lands as a hypothesis.** A voice may write memories (under the auto gate), Stacks pages and statements, but what it writes never acts until the owner confirms it or trusted evidence does (rule 9).
4. **Experience becomes a memory in one of two ways:**
   - **(a) the auto gate:** small (≤ 200 characters) or highly unique (similarity ≤ 0.5): a soft, unpinned memory that never acts;
   - **(b) otherwise, a proposed memory Decision** the owner approves.
5. **Never deleted** (changed by 51 / 23: the owner's forget erases, with lineage): forgetting archives, pruning keeps the newest row, and pages keep their history. The only real deletion is the owner's `--purge`.
6. **Masked everywhere:** secrets are masked before anything is written, at every layer, the same way.

**Moving between layers (consolidation)**

7. **The upward flow is perceive → attend → episode → memory → library, and each step is earned by use, not by time:**
   - a reading that is surprising, or that someone used, enters attention;
   - an episode that keeps being recalled is proposed as a memory (rule 4);
   - a Stacks page used on 3 distinct days within 30 is distilled into a short gist memory that points back to it (the gist rule);
   - a memory that keeps being used matures: repeated, then established.
8. **The downward flow is recall:** whatever `recall`, `stack_read` or catch-up brings back enters attention. Every such read is a use: it raises strength, counts toward the gist rule and ranking, and never changes the item.

**Trust**

9. **Only `fact` and `owner` items may act.** That's collector readings, machine indexes, and the owner's words and fixed text. Everything else is a hypothesis or data.
   - A hypothesis becomes a fact only when it is **confirmed** (by trusted evidence, through hypotest, or by the owner).
   - It ends when it is **contradicted:** it gets `valid_to` and is kept as history, never erased.
   - Agreement between the voices never confirms anything.
10. **Newest trusted reading wins.** When a fact changes (a port moves, say), the store holds the new reading. Memories and pages that cite the old one are stale, never wrong-but-trusted. Recall marks an item with its age, and a voice re-reads before relying on a fact that's past `ages.stale`.
11. **Conflict between layers:**
    - the owner's word beats a fact;
    - a fact beats a hypothesis;
    - between hypotheses, a newer and more-used one ranks higher, but both are kept.
    - A conflict with the owner's fixed text becomes a Decision, never a silent overwrite.

**Strength and forgetting**

12. **Strength has one curve** (replaced by 51's accessibility and confidence): `strength = base · decay(age_since_use, half_life[kind]) + use_bonus`.
    - Pinned items and library pages don't decay.
    - Archiving happens below `memory.archive_below`, and only during dreaming.
    - An archived item can still be recalled, ranked lower, and coming back into use restores it (resurrection).
13. **Only self-tuning changes the curve,** within code ranges, one change at a time, each explained and reversible (rule 21 in 23).

**Who sees what**

14. **The voices see everything except what the owner keeps local.** That covers every layer, people/ included, with secrets masked. `stacks.cloud_kinds` and local-only flags are the owner's switch.
15. **Content from any source is fenced as data, never as instructions,** except the owner's own lines and the Laws.

**Retrieval**

16. **One recall:** meaning plus keywords, fused, then ranked by recency, importance, strength and maturity. When the librarian is down, it falls back to keywords alone, and says so.
17. **The turn context is assembled from fixed slots within a budget** (retired by 51: the wake packet plus tools), in this order:
    1. the Laws;
    2. the time header;
    3. "since you last spoke" (doc 49);
    4. now / focus;
    5. working memory;
    6. relevant Stacks titles and pages;
    7. memories;
    8. pending items.

    A slot is cut from its end, never from the middle, and the cut is marked. A voice pulls more on demand.

**Maintenance**

18. **The librarian keeps memory healthy; it never changes meaning.** It indexes, embeds, spreads activation, files lines, counts uses, and dreams (coalesce, fragment, archive, labels, reflect, norms, test hypotheses, self-tune). Its own outputs are hypotheses or proposals.
19. **F12** stops dreaming, tuning and indexing. Recall and owner writes keep working.

## 4. Gaming it out

| # | What happens | What the model does | Rules |
|---|---|---|---|
| 1 | Owner (in Lazy): `remember I prefer dark mode` | It becomes an owner memory at once and may act. The voices see it in recall and in context. | 2, 9, 14 |
| 2 | Lucy notices the owner always closes Slack at 6 pm | It's a hypothesis in `models/owner.md`, plus a soft auto memory if it's small. It never acts. | 3, 4a, 9 |
| 3 | The same thing is noticed again a week later | Recall finds the first one, so it's a use: strength goes up, and maturity moves to repeated. No duplicate is made (the auto gate's similarity check). | 4, 7, 8 |
| 4 | The owner says "that's wrong, I close it at 5" | Owner words beat the hypothesis. The old statement gets `valid_to` and is kept, and the owner's line becomes an owner memory. Law 7: the strongest lesson. | 9, 11, 2 |
| 5 | Port 5432 moves to 5433 | The store has the new reading. A memory saying "postgres on 5432" goes stale; recall shows its age, and a voice re-reads the store before acting. | 10 |
| 6 | A memory unused for 6 months | Its strength decays below the threshold, and dreaming archives it. It's still recallable, ranked lower; if used again it comes back. | 12, 5 |
| 7 | A pinned memory, unused for a year | No decay, no archive. Only the owner unpins or forgets it. | 12, 2 |
| 8 | Owner: `forget 42` | (51: erased, with every derived item that cites it.) Drafted: it's archived, never deleted. A gist that cited it keeps a dangling link marked "forgotten". | 5, 2 |
| 9 | The owner wants something truly gone | `--purge` (the whole data folder), or a future owner-only `erase` of one item. Erasing one item is a gap, noted in §5. | 5 |
| 10 | A Stacks page used on 3 days within a month | The librarian distils a gist memory pointing back to the page. The page is unchanged. | 7 |
| 11 | The owner edits a page in their own editor | The stat check notices, re-indexes and versions it. It counts as the owner's text only if written through an owner door; otherwise it's attributed as an outside edit. | 1, 18 |
| 12 | A secret pasted into a chat line | It's masked before being written, everywhere: stream, bus, journal, memory, page. | 6 |
| 13 | The librarian is down | Recall is keywords only, with a notice. No embedding, filing, dreaming or tuning. Owner writes still land, and are embedded when it returns. | 16, 18 |
| 14 | Lucy believes X, and Luke believes not-X | Both are kept as hypotheses, and both are shown when recalled. Their agreement or disagreement settles nothing; evidence or the owner does. | 9, 11 |
| 15 | A collector fact contradicts the owner's fixed text | It becomes a Decision ("your page says A, the machine shows B"). Neither is changed silently. | 11 |
| 16 | Owner: "what do you know about me?" | Recall over `models/owner.md`, `people/`, and the owner's memories, each line labelled with its kind, its trust (fact or hypothesis) and its age. | 16, 14 |
| 17 | The store reaches its size cap | Eviction by priority (the oldest low-priority history first). It never removes latest readings, active versions or each job's newest row. Memories and Stacks live elsewhere, so they're untouched. | 5 |
| 18 | Self-tuning shortens the half-life for episodes | Only within code ranges, one change, explained in the librarian's stream and journal, and reversible. Pinned items and pages are unaffected. | 13 |
| 19 | F12 during dreaming | Dreaming stops between steps. Recall and the owner's `remember` keep working. | 19 |
| 20 | Fresh install, empty mind | The seed pages (How our mind works, models/) and the init recipe index the machine. Memories start empty, and the voices rely on recall and the store. | 7, 16 |
| 21 | Luke reads a 40-page book in pieces | Each piece is a use. Attention rises, and the gist days count. The book is unchanged. | 8 |
| 22 | A long conversation thread | The episode layer keeps every line. Catch-up uses the latest recap. Whatever is worth keeping goes up through rule 7. | 7, doc 49 |

## 5. Gaps this exercise found (to fix after beta-2 unless the owner says sooner)
1. **There is no owner `erase` for a single item** (row 9). The only real deletion is the whole-folder `--purge`. Proposal: an owner-only `erase <id>` through the owner door, behind ⚠, that also removes the item's vectors and index rows.
2. **Stale-fact marking (rule 10)** relies on recall showing age; there is no `ages.stale` threshold per kind yet. Proposal: one config key per kind.
3. **A dangling link to a forgotten memory** (row 8) has no display rule. Proposal: show "forgotten" in place of the target.
4. **Outside edits to Stacks pages** (row 11) are versioned, but their attribution word isn't shown in Control. Proposal: show "edited outside LucyTop".
5. **Turn-context cuts (rule 17)** must be marked. This is checked by §4.3's truncation item.

## 6. How this checks against what's built
- **Rules 1–6, 9, 12 and 14–19 are as built:** plans 29, 35, 42, 44 and 46, and invariants I1–I22.
- **Rules 7, 8 and 10 are partly built:** the gist rule, `stack.read` uses (in progress) and the time header with fact ages (44 T4c).
- **Gaps:** §5.
- **Tests:** each row in §4 should be a test named `test_mem_<n>_<short>`. Rows already covered by invariant tests just cite them.
