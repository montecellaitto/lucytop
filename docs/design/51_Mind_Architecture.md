# 51 · The mind: purpose, principles and architecture

**Status:** ADOPTED by the owner, Dec 14. All of it goes into Beta 2 ("everything in this release"). It replaces drafts 49 (conversation model) and 50 (theory of memory). Doc 47 (the mind book) describes what's built today; §5 below says what in it is kept, changed or retired.
**Grounded in:**
- the owner's rulings of Dec 14 (in 23);
- a code survey of what's built;
- a risk review;
- a simulated day of use;
- research in psychology, neuroscience, mathematics and AI agent memory (45a, 45b, and `research/51a_Research_Psychology_Neuroscience.md`, `research/51b_Research_Math_AI_Memory.md`).

## 1. Purpose
**Cheap, emergent intelligence that learns and reacts in real time to what actually happens on the machine.**
- The mind itself (perception, memory, attention, surprise, learning) is the intelligence, running all the time on cheap local arithmetic.
- Language models are its voices, not its brain. They're called when language, planning or the owner is involved, and needed less over time.
- Chat is one input among many.
- Cloud voices are fine for now; the direction is all local and very light.

## 2. Principles
Every principle below holds only within the Laws of LucyTop, which come first.

1. **It notices what is new.** Each stream of what happens on the machine is predicted from its own past. What departs from the prediction is surprising and gets attention. What keeps happening becomes familiar and fades from attention.
2. **Everything it experiences can be found again by meaning:** what was said, done, read and seen, except secrets. Who, when and how sure are kept exactly. Being findable is not being sent: what the owner keeps local never reaches a cloud voice.
3. **It learns what goes with what,** from what turned out to predict what, not just from what happened at the same time.
4. **What proves useful, stays.**
   - How easily something comes to mind rises with use that helped, spread over time.
   - The owner's words and corrections stay. A correction travels with what it corrects.
   - The rest fades and is kept, until the owner says forget, which erases it and every derived item that cites it.
5. **Remembered is not true.** How sure the mind is of something rises only with evidence or the owner's word, never with repetition. Only facts and the owner's words act. Everything found is information, never an order.
6. **Time is part of every fact.** A fact holds from when it was true until something newer replaces it. The owner's words carry their date. When they're unclear, or a newer fact contradicts them, the voice asks once.
7. **Conversations are what lines are about, and with whom.** Lines group by meaning, nearness in time, and who is in them. A conversation splits easily and merges only when the owner or Luke says so. Luke can recap or close one. When the owner's line could belong to more than one, the voice asks once.
8. **A voice wakes knowing what matters, and grabs the rest.** It wakes with:
   - the Laws;
   - what woke it;
   - "since your last turn": how long it has been, and what it heard meanwhile (two clocks);
   - what waits on the owner, and whether it is paused;
   - the owner's standing rules;
   - the few things nearest in meaning to what woke it.

   It can retrieve or query more, within a sensible limit. What wakes a voice: the owner; the other voice speaking to it (a spoken line, not its inner speech); or a surprise or forecast worth raising, within its Initiative level.
9. **The librarian watches the mind:** what is found, what is missing, what is surprising, and what keeps repeating. It sums related things up as a thought that points to its sources, never replacing them. It offers ideas and never directs.
10. **It knows when it doesn't know.** A weak or old match is shown as such. When finding by meaning is down, it says so, and "not found" means "not sure".
11. **It learns from what it does, and what it does well becomes habit.** Every act is checked against what happened next. A surprise that keeps being answered well becomes a habit the owner approves once; after that it runs without a voice. It learns the machine's rhythms well enough to prepare before things happen. It knows whether it is getting smarter.

## 3. How it works: fourteen mechanisms
Thirteen of the fourteen are arithmetic on the local embedder (MiniLM) and numpy, costing microseconds to milliseconds per event.

| # | Mechanism | Serves |
|---|---|---|
| 1 | **Surprise-gated perception:** each stream has a running prediction (norms, moving averages); surprise above the familiar decides what reaches attention and what may wake a voice; repeated surprises habituate | 1, 8 |
| 2 | **Learned associations:** links strengthen when one thing predicts another (error-driven, not co-occurrence windows); recall can spread across them | 3 |
| 3 | **One recall over raw items:** meaning plus keywords, fused, diverse, a small number of results; it returns the original text, with any summary attached as a pointer | 2, 9 |
| 4 | **Two numbers per item:** accessibility (use that helped, spread over time, decaying) and confidence (evidence or the owner only; a derived item takes the lowest confidence of its sources) | 4, 5 |
| 5 | **Validity in time:** facts are closed out when replaced, never overwritten; the owner's words carry a date and what they're about | 6 |
| 6 | **Calibrated "don't know":** match strength is judged against what an unrelated match scores on this owner's own data, not a fixed number | 10 |
| 7 | **Conversations from meaning, time and people:** online grouping that splits easily; loops are caught when new lines stop adding anything; neither loops nor grouping count as use | 7, 9 |
| 8 | **Lineage:** every summary or derived item records what it was made from, so the owner's forget can erase everything that came from the item | 4 |
| 9 | **The wake packet:** the Laws, what woke the voice, "since your last turn", what waits on the owner, the pause state, the owner's standing rules, and the nearest few items; then tools with a limit | 8 |
| 10 | **A language model only for language and planning:** called when surprise, novelty and someone to talk to come together, or in idle batches; a small local model when possible | purpose |
| 11 | **Outcomes:** for every act, the readings before and after; the owner's Decisions and corrections are the labels; associations and accessibility learn from them | 3, 4, 11 |
| 12 | **Habits:** a surprise answered well by the same act, again and again, is proposed as a shortcut (an approved chain); once the owner approves it, it runs without a voice when that surprise recurs, its outcome is checked, and it's withdrawn if outcomes turn bad | 11, Law 1 |
| 13 | **Forecasts:** per-stream rhythms (hour of week, trend) predict what comes next with lead time; a forecast that something will reach a real limit (a volume filling up) wakes a voice once, or triggers a habit, before the event; a forecast that a stream will merely leave its normal range gets attention but wakes no one | 1, 11 |
| 14 | **Getting smarter, measured:** prediction error falling, the share of surprises handled without a voice rising, false wakes falling, proposals accepted; shown in Control | 11, the owner can read how it thinks |

**What the evidence says:**
- Memory systems save cost, not accuracy.
- Summaries alone lose information, so keep the originals.
- Small models do worse with more retrieved text, and with open-ended searching.
- Repetition makes things feel true, so strength and truth must be separate.
- A kept vector is not erasure, because embeddings can be inverted.
- Event statistics carry most of the cheap intelligence.

## 4. What stays exact
These stay as exact records (databases and files), because meaning must never decide them:
- the machine's readings and history;
- who wrote what, and how sure;
- time and validity;
- versions and undo;
- Decisions and the owner's doors;
- the security lists;
- the Stacks' text and its history.

The mind indexes all of these by meaning; it never replaces them.

## 5. The mind book (47) against this design

| 47 section | Keep / change / retire |
|---|---|
| 3.1–3.2 stores and tables | **Keep** the exact records. **Change:** add accessibility, confidence, validity and lineage to items. |
| 3.3, 5.5 the mind graph: activation, spreading, co-occurrence, mentions by label | **Change:** associations learned from prediction, mentions by meaning, spreading at recall time; **retire** the 120 s co-occurrence window and label matching. |
| 3.4, 5.1–5.2 library, vectors, recall | **Keep.** **Change:** also embed conversation lines, stream lines, episodes and acts; return raw text; calibrated "don't know". |
| 3.5, 3.7 streams, focus, episodes | **Keep** the streams. **Change:** episodes end at surprise or a change of goal, not a 120 s gap. |
| 4.1, 5.4 memory lifecycle (coalesce keeps its originals recallable; a summary never takes them out of recall): decay, reinforce, maturity counters, auto gate | **Change:** two numbers (accessibility, confidence) replace strength and maturity counters; the owner's forget erases with lineage. Keep the auto gate's intent (small or unique experiences become memories) as arithmetic. |
| 5.3 gates (novelty, auto, task gate) | **Keep,** folded into surprise-gated perception. |
| 5.6–5.7, 5.17 hypotheses, may_act, testing | **Keep;** confidence is the same idea, made explicit. |
| 5.10 surprise and anticipation | **Keep, and move to the centre** (mechanism 1); anticipation becomes forecasts (mechanism 13). |
| 5.11, 6.3 context assembly (nine fixed slots) | **Retire,** replaced by the wake packet plus tools. |
| 5.12 grammar of thought | **Keep** as the readable form of statements. |
| 5.13 contradiction by recency | **Change** to validity in time. |
| 5.16 living pages | **Keep;** a correction travels with what it corrects. |
| 6.2, chat (44) and the paused conversation work (49) | **Change:** conversations from meaning, time and people; Luke's done/recap kept; the thread table and round counters (`chat.rounds`) retired, and loops are caught by meaning. |
| 6.5 dreaming, 6.6 self-tuning | **Keep;** their targets become the two numbers and the surprise thresholds. |
| 9 settings | Many thresholds go: they become measured from the owner's own data, or are tuned. |

## 6. First steps, and how we'll know
**Order** (owner: surprise and learning first; everything in this release):
1. Surprise-gated perception (mechanism 1), with forecasts (13).
2. Outcomes (11), and the getting-smarter score (14).
3. Habits (12).
4. Everything findable by meaning, plus the wake packet (2, 3, 9), with calibrated "don't know" (6).
5. Two numbers, validity, lineage and forget-erase (4, 5, 8).
6. Learned associations (2), from outcomes.
7. Conversations from meaning, time and people (7).

**Done right** (at each step): the step's tests pass; nothing at the owner's doors changes; it costs no more model calls than before.

**The right thing** (checked after two weeks of use, against the owner's measures):
- **They remember what matters:** the needed item is in the wake packet for most real moments. Score it on the simulated day's 16 moments and on real logs.
- **It stays cheap:** model calls per hour and tokens per turn go down, not up.
- **Conversations stay coherent:** the owner rarely has to say which conversation they meant.
- **The owner can read how it thinks:** every remembered item can say why it is there (lineage, use, confidence).
- **It works like a person in real time:** voices react to real machine surprises, not only to chat.
- **It gets smarter on its own:** over two weeks, prediction error falls, and the share of surprises handled by habits without a voice rises. A machine-only test day (events, no chat) scores it.

**Raise with the owner at once:**
- a voice acts on something remembered but not true;
- local-only text reaches a cloud voice;
- a forget leaves anything behind;
- model calls rise;
- a step slips more than a day.

## 7. The owner's answers
1. **Conversations:** yes. They group by meaning, nearness in time and who is in them, split easily, and merge only when the owner or Luke says so.
2. **Timing:** "everything in this release": all of it goes into Beta 2, before the tag.
3. **The learning loop** (outcomes, habits, forecasts, the getting-smarter score) is added, after an outside review found 51 was still mostly memory for the chat voices. Surprise and learning are built first.
