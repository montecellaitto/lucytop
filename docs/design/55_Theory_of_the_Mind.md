# 55 · A theory of LucyTop's mind

**Status:** THEORY, v0.4, Dec 16. Every open question (Q1–Q12) has the owner's answer, recorded in the table near the end. Copied from the owner's working draft "A theory of LucyTop's mind" (artifact `6LhKkaog5YjdLyXxdSf5SG`, which also holds the reference diagrams) and kept in its own words. "You" in the text is the owner.
**Relation to 51:** 51's fourteen mechanisms stand. This doc replaces 51's purpose sentence (Ish, Dec 16): "A mind of linked ideas that you and your voices share. It notices what matters on the machine cheaply and all the time, thinks in words only when it is worth the usage, and gets better at both." Where the two differ on what the graph holds (ideas only), what a memory is (an idea), and who referees (Mike), this doc wins.
**Companions:** 52 (architecture and communication: the named blocks and memory-state blocks follow this doc's levels), 53 (the next-phase plan), 54 (the interface), 56 (the Beta 3 implementation plan: M3 builds the idea model, M4 the recall walk, M5 Mike and the usage budget).
**Laws:** 48 comes first. The proposed Law 6 wording that follows from the role map here is in 52 §8; only the owner adopts it.

## How to read this

This is a first draft of one theory that holds LucyTop’s mind together, written to be argued with. It keeps everything doc 51 got right and re-centres it on the decisions of Dec 16: the mind graph holds ideas, voices are perspectives on a shared bus, and Mike and the librarian are one metacognition.

**Inputs.** Design docs 26, 32, 33, 45, 47, 48, 49, 50 and 51, the research notes 45a, 51a and 51b, and the `knowledge/` code on `main` (mainly `mind.py`, `ideas.py`, `memory.py`, `recall.py`, `librarian.py`). Plus the Dec 16 architecture doc (sections on the mind, communication, E and H) and the design canvas.

**Marks.** **(guess)** means my own proposal or reading, not something decided or checked. **(Ish)** means a decision you made. Every open question has a number (Q1, Q2 …) and is collected at the end.

**v0.2 (Dec 16).** Takes in your answers to Q1, Q2, Q4, Q5 and Q6, and adds how ideas and memories move between the bus and the graph.

**v0.3 (Dec 16).** Your answers to Q7, Q8, Q9, Q11 and Q12 are in, plus three corrections: one reference that was cited from memory, HippoRAG’s figure (question answering, not retrieval), and the bus rule now marked as a proposal.

**v0.4 (Dec 16).** Your role map (Mike consciousness, Luke executive function, Lucy action, librarian limbic system, bus corpus callosum), the Stacks as the top level of memory, recall that always reaches the lowest level, and a tab of reference diagrams (kept in the source artifact).

## What changed on Dec 16, and where it pulls against doc 51

Doc 51 (adopted Dec 14) says the mind is local arithmetic over machine events, and language models are voices on top that should be needed less over time. Its centre is surprise, outcomes and habits. Dec 16 moved the centre to ideas and to the voices that think them. Both are right, but today nothing says how they fit, and that gap is the source of most of the friction.

| Doc 51 (Dec 14) | Dec 16 decisions | The tension |
|---|---|---|
| The mind graph holds machine entities, episodes, memories and ideas | The graph holds ideas only. Things and events live in the exact world record **(Ish)** | Ideas are made by thinking, and thinking costs model calls. Doc 51 promised the mind would be cheap arithmetic |
| Voices are called only when surprise, novelty and a listener meet | Each voice has a perspective and listens, reacts and injects on the bus **(Ish)** | If every voice reacts to everything with a model, usage explodes. If none does, the voices are not really listening |
| The librarian is metacognition and never directs | Mike and the librarian are one metacognition, automatic and deliberate **(Ish)**. Mike routes, referees, distills and holds the one approval queue | Doc 51 has no deliberate controller. Who decides what is front of mind, and who spends the budget? |
| Memory has seven layers and four vocabularies: nodes, memories, library chunks, Stacks pages | Ideas are malleable, revisable and composable **(Ish)** | A thought, a memory, a hypothesis and a note are all ideas, but each lives in a different store with its own rules for strength, time and source |
| Work is either a voice’s focus or one of Luke’s plans | Front of mind, tracked (open loops) and planned are three weights of work, all visible to you **(Ish)** | Open loops have no home in the mind model yet |
| Local models are the direction; cloud is fine for now | The engine is your Claude Code subscription, with no paid API. Usage is the budget **(Ish)** | The cost model changes from tokens to a rolling usage allowance shared by every voice |

The theory below keeps doc 51’s mechanisms almost whole. What it adds is the missing middle: what an idea is, how ideas get made cheaply, how voices listen without spending, and who controls attention.

## The theory in one page

**LucyTop’s mind is a shared workspace of ideas. A silent chamber keeps it, voices think in it, and one metacognition decides what it attends to and what it spends.**

The bicameral framing is an engineering split and no more (Ish): two chambers with one boundary between them:

- **The silent chamber** runs all the time on local arithmetic. It perceives the world record, scores surprise, keeps activation, walks links, consolidates, and proposes. It never speaks in sentences and never spends usage.
- **The speaking chamber** is the voices (Lucy, Luke, Mike, and the librarian when it needs words). Each turn costs usage. A voice turns what the silent chamber raised into language, plans and acts, and leaves new ideas behind.
- **The boundary is ignition.** An item crosses from silent to spoken only when it wins front of mind and a perspective is strongly relevant to it and there is budget. This is the global workspace idea used as an engineering rule, not a claim about consciousness.

*(Diagram in the source artifact: the two chambers, the idea graph between them, and one metacognition.)*

The silent chamber keeps the idea graph from the world record; voices think in it only when an idea ignites, and Mike and the librarian are the two modes of one metacognition.

**The roles, mapped to a brain (Ish).** Each part has one job, named after the part of a brain that does it. This is a map of roles, not a claim about anatomy.

| Part | Brain counterpart | Its job |
|---|---|---|
| **Mike** | Consciousness | What is reportable and deliberate: talks with you, holds front of mind, decides who does what, spends usage, presents approvals. A general AI that can use the whole computer for you, not just control it |
| **Luke** | Executive function | Plans, sequences and keeps goals on track; leads Lucy’s work |
| **Lucy** | Action | Carries out acts on the machine and reports outcomes |
| **Librarian** | Limbic system and memory management | Salience and surprise, filing, consolidation, the Stacks’ upkeep, the mind’s automatic signals |
| **Bus** | Corpus callosum | The one connection between the two chambers: everything crossing between silent and speaking goes over it, and it keeps the record |

Nine claims make up the theory:

1. **The bus remembers, the graph is the present.** The bus keeps everything the mind heard and did until your forget. The graph is the current state of the bus: what can come to mind now **(Ish)**. The world record and know-how sit beside them.
2. **One idea model.** Thoughts, notes, hypotheses, open loops, plans, composites, and live episodes and conversations are all ideas with the same fields: revisions, links, two numbers, validity, lineage, author, local_only.
3. **Ideas move along one axis.** Stored on the bus, accessible in the graph, active in a working set, front of mind, spoken. Cues, use and surprise move them up; time and disuse move them down; only your forget removes them.
4. **Ideas are malleable but never silently rewritten.** A change is a new revision on the bus. A composite is marked stale when a part changes and gets revisited.
5. **Weight of work is a property of an idea, not a separate system.** Front of mind is activation, tracked is a commitment (an open loop), planned is a commitment with steps.
6. **One activation equation drives attention and recall.** Accessibility plus what spreads from what is in mind now. Recall walks the graph and reaches dormant items on the bus, bringing them back.
7. **The voices are one mind.** They listen in arithmetic and speak by ignition. An outside perspective can be spun up, but it stays external and does not join the mind **(Ish)**.
8. **One metacognition, two modes.** The librarian monitors and keeps the mind automatically. Mike controls deliberately and is your primary interface, though you can address any voice **(Ish)**.
9. **Usage is the attention budget.** Every model turn is paid out of one shared allowance, and Mike allocates it the way attention allocates a limited mind.

## Where things live: the bus, the graph, the world, know-how

**The bus is the mind’s long-term memory and the graph is its present.** The graph is the most current state of the bus, and the bus is the more persistent of the two **(Ish)**. Everything else follows from that split.

| Place | What it holds | How long | Human counterpart |
|---|---|---|---|
| **Bus** | An append-only stream of everything the mind heard and did: your lines, voice lines, thoughts, every idea revision, links, loop changes, surprises, acts, outcomes | Permanent, until your forget | Long-term memory: everything stored, whether or not it comes to mind |
| **Graph** | The current state folded from the bus: live ideas, live episodes and conversations, open loops, links, activation | While an item stays accessible | What can come to mind now |
| **Front of mind** | The few most active ideas in the graph; each voice also has its own working set | Seconds to hours | The focus of attention |
| **World record** | The collector’s exact machine state and history | Retention rules | The world as sensed, before it is noticed |
| **Know-how** | Tools, chains, habits, skills, prompts | Versioned | Procedural memory |

**Three levels of memory (Ish).** The lowest level is the bus: raw, complete, everything. The middle is the graph: what is current. The top is the **Stacks**: important things saved for later as readable pages (projects, people, research, how this computer is set up, your life admin), versioned in git.

- **Recall always reaches the lowest level (Ish).** It returns the raw lines from the bus. A composite or a Stacks page comes back as a pointer to those lines, never in place of them, so a summary can’t drift from what was actually said or seen.
- **Important things are saved to the Stacks (Ish).** What you ask to keep; what Mike produces for you (research, plans, life admin); and what keeps proving useful (doc 41’s gist rule: used on three distinct days within 30). Every Stacks page cites its bus sources, so forget still cascades.
- **Seen once, not looked up again (Ish).** Before a voice looks something up on the computer, recall checks memory first. What it saw last time comes back with its age, and it re-reads the world only if that is stale or contradicted. This saves usage, compute and time, and old observations meeting new ones is where new ideas come from. (How the computer itself is indexed is covered by the architecture work.)

**The graph is a fold of the bus (guess, from your answer).** Every change to the graph is a bus event first: an idea made, revised, linked, committed, faded or rehydrated. Replaying the bus rebuilds the graph exactly. This is the event-sourcing pattern, and it gives three things for free: the system map can trace any idea to its causes, the replay harness can test the mind, and nothing is ever overwritten.

**Memory and a memory are different (Ish).** *A memory* is just an idea: a snippet of text, a piece of information, prompt context, a question, a reply, a relation, or a collection of these. *Memory* is the set of places memories live. The places are different kinds of thing and are used at different times.

| Where a memory lives | What kind of place it is | Used when |
|---|---|---|
| **Graph** | A live network of current ideas with activation | All the time: attention, front of mind, every turn’s thinking |
| **Bus** | An append-only log, indexed by meaning and keywords | At recall’s lowest level, when something dormant is needed, for replay and tracing causes |
| **Stacks** | Readable pages in git, each with related embeddings and sources | When knowledge is needed again later: a project, a person, research, how this computer is set up |
| **World record** | Exact tables of machine state and history | When acting on or checking the live machine |
| **Know-how** | Versioned tools, chains, habits, skills, prompts | When doing something |

Psychology makes a similar split between what is *available* (stored somewhere) and what is *accessible* (can be retrieved now). Here a memory is always available on the bus, and is accessible when it is in the graph or a Stacks page points to it. “Remember I prefer dark mode” makes an owner idea and pins it in the graph, so it never fades.

**Episodes and conversations are both (Ish).** A live episode or conversation is a node in the graph whose parts are its lines, and the lines themselves are bus events. When it ends it stays in the graph as a composite and fades like any idea, while every line stays on the bus.

**The world reaches the bus only when it matters (guess).** The collector keeps exact readings in the world record. Perception writes a bus event when a reading is surprising or an act’s outcome comes in (doc 51 mechanism 1), so routine readings never clutter memory. This is a change: today’s bus also carries routine state events, which would move to the world record.

## How ideas and memories move

**An idea moves along one axis: from stored, to accessible, to in mind, to spoken, and back down again.** Up-moves are driven by cues, use and surprise; down-moves by time and disuse. Nothing is lost on the way down, because the bus keeps it, and only your forget leaves the bus.

*(Diagram in the source artifact: where ideas live and how they move between the world, the bus, the graph and the voices.)*

Everything a voice or you does goes onto the bus first, and the graph folds it into the present. Ideas rise into working sets and front of mind by activation, ignite a voice when worth the usage, and sink back into the bus as dormant when unused, ready to be rehydrated by recall.

### The movements

Each movement is one kind of bus event, so it is logged, replayable and visible on the system map.

| # | Movement | From → to | Triggered by | Who | Usage |
|---|---|---|---|---|---|
| 1 | **Perceive** | World → bus | A reading departs from its prediction, or an act’s outcome arrives | Arithmetic | None |
| 2 | **Form** | Bus → graph | A new idea: from you, from a voice’s turn, or from arithmetic (a surprise, a bridge, a learned link) **(Ish: arithmetic can make ideas)** | Anyone | None beyond a turn already taken |
| 3 | **Attend** | Graph → working set → front of mind | Activation rises: heard on the bus, recalled, a loop’s cue fires, you focus on it | Arithmetic; Mike can pin or drop | None |
| 4 | **Ignite** | Front of mind → a speaking voice | Relevance to a voice’s lens, Initiative allows, budget allows | Mike schedules | Usage |
| 5 | **Revise, link, compose** | Within the graph, written to the bus first | A voice or you rewords, connects or groups ideas; a part changing marks its composites stale | Voices, you, librarian | Only if a voice does it |
| 6 | **Commit** | Idea → open loop → plan | Someone takes it on; Luke plans it | Any voice, you | Planning costs a turn |
| 7 | **Settle** | Front of mind → graph | Activation decays (minutes); a planned loop stops competing until its cue | Arithmetic | None |
| 8 | **Go dormant** | Graph → bus only | Accessibility falls below the floor, timed from your own use patterns (Ish). Pinned and owner ideas and open loops never go dormant | Arithmetic | None |
| 9 | **Rehydrate** | Bus → graph | A cue finds a dormant item by meaning or keywords over the bus index; it comes back as it was, with its old links, flagged if anything newer contradicts it so a voice re-checks before relying on it (Ish) | Recall | None |
| 10 | **Consolidate** | Bus and graph → graph | While idle: merge duplicates, turn clusters into composites, pull ideas out of finished episodes, close out superseded facts | Librarian, with a voice to word composites in idle batches | Small, scheduled |
| 11 | **Supersede** | Revision → history | A newer fact or revision replaces it; `valid_to` is set, the old one stays on the bus | Anyone with evidence, or you | None |
| 12 | **Forget** | Bus and graph → gone | Your forget: erased with everything derived from it (lineage), leaving a tombstone without content | You only | None |

### Three clocks

| Clock | What it governs | Rough scale (tuned from your own use) | Raised by |
|---|---|---|---|
| **Activation** | Working sets and front of mind | Minutes | Being heard, recalled, cued, focused |
| **Accessibility** | Staying in the graph versus going dormant | Days to weeks | Use that helped, spread over time (doc 51) |
| **Confidence** | Whether an idea may act | Doesn’t decay; only evidence or you change it | Evidence, your word |

The three are independent. A wrong idea can be very accessible, and a true one can be dormant. That separation is doc 51’s “remembered is not true”, kept whole.

### What arithmetic-made ideas are like

Arithmetic can form ideas **(Ish)**. To keep that cheap and honest (guess):

- **Plain and marked.** Template wording (“disk latency rises after Dropbox sync”), author `librarian`, low confidence. A voice may reword it later as a revision.
- **Short-lived unless used.** They start with low accessibility, so they go dormant quickly unless someone recalls or uses them. That keeps the graph from filling with machine chatter.
- **Rate-capped.** As `ideas.py` already does per window and per hour.
- **Never act.** Like every hypothesis, until evidence or you confirm them.

### One idea’s life, as an example

1. A disk-latency surprise lands on the bus (**perceive**). No idea refers to it, so arithmetic **forms** one: “disk latency spiked during Dropbox sync”.
2. It is new and surprising, so it climbs into front of mind (**attend**). It fits Lucy’s lens and there is budget, so Lucy speaks (**ignite**), checks it, and **revises** it: “Dropbox re-sync of the Photos library causes the latency”.
3. You say “keep an eye on that”, so it becomes an open loop with a cue: the next sync (**commit**). It **settles** out of front of mind.
4. Two weeks pass without a sync. The loop stays in the graph; the original surprise idea, unused, **goes dormant**.
5. A sync starts. The cue fires, the loop returns to front of mind, and recall **rehydrates** the old surprise idea and its link to Dropbox. Lucy has the history without anyone re-explaining it.
6. Overnight the librarian **consolidates** the loop, the surprise and Lucy’s finding into a composite: “Photos re-sync and disk latency”.

## An idea: anatomy, revisions and composites

An idea is one unit of meaning with a history. Every kind of idea has the same fields, so every rule in the mind is written once.

| Field | What it is | Why |
|---|---|---|
| `text` | The current wording, plus its revision chain (`rev`, `prev`) | Ideas are malleable; the history stays (doc 51 “revisions, not overwrites”) |
| `kind` | Its form (a snippet, information, prompt context, a question, a reply, a relation, a collection) and its role (thought, note, hypothesis, loop, plan, composite, episode, conversation, model) | Kinds change rendering and defaults, never the rules |
| `author` | Who voiced it: you, Lucy, Luke, Mike, librarian | Source is stored, never inferred, so “Lucy thought X” never comes back as “X” (source monitoring) |
| `refs` | Pointers into the world record: a disk, a file, an episode, a line | An idea refers to things; current readings are fetched when shown |
| `links` | Typed edges to other ideas: `part_of`, `supports`, `contradicts`, `predicts`, `refines`, `about`, `similar` | Recall walks these |
| `accessibility` | How easily it comes to mind: use that helped, spread over time, decaying | ACT-R base-level activation (doc 51 mechanism 4) |
| `confidence` | How sure: raised only by evidence or your word, never by repetition | Remembered is not true (doc 51 principle 5) |
| `valid_from`, `valid_to` | When it held | Time is part of every fact |
| `lineage` | What it was made from | Forget cascades; derived confidence is the lowest of its sources |
| `commitment` | none, tracked, planned, done, dropped | Weight of work (next section) |
| `local_only` | Never reaches a cloud voice | Law 4 |

**Two more fields (Ish).** Every idea and every Stacks page also carries:

- **related: embeddings of what it was related to when it was made.** These are the context it was learned in: the conversation, the task, the ideas in mind at the time. During recall, a hit spreads through these as well as through explicit links, so one memory triggers others even when nobody wrote the link. Psychology calls this encoding specificity: a memory comes back best when the cue matches the context it was stored with.
- **source: where and how it was found.** A web page and its address, a file path, an app, the tool or search that found it, and when. Mike remembers the concept and the way back to it, not the whole source. Having read a Wikipedia article, he keeps the gist and the link; when detail is needed, recall says where to look and he re-reads only that part. This keeps memory small, saves usage, and makes every fact traceable.

**Malleability.** Any voice or you can reword, correct, merge or split an idea. Each change is a new revision with its author. The safest trigger for revising comes from reconsolidation research: revisit an idea when it is recalled and something contradicts it, not on a timer. A small mismatch is edited in place; a big one becomes a new idea that `refines` or `contradicts` the old.

**Composites are chunks.** A composite is an idea whose parts are ideas (`part_of`), with its own text. Chess studies on chunking found that experts hold familiar groups of pieces as single units, which is what lets them see more at once. A composite works the same way: it enters front of mind as one slot, and recall can open it into its parts. Composites can nest.

**Staleness, not silent edits.** When a part gets a new revision, its composites are marked stale. The librarian queues them for a revisit, and a voice or you rewrites the composite text. The published note-linking system A-MEM lets a model rewrite older notes automatically; the repo’s own research flagged that as drift, so here a rewrite is always a visible revision.

**Who may form an idea (Ish).** You, every voice, and the silent chamber’s arithmetic. Arithmetic-made ideas are marked, low-confidence and short-lived unless used (see “How ideas and memories move”).

**Who may close, revise and pin (Ish).** The loop’s owner closes it. Anyone may revise a composite, always as a visible revision. Only you pin an idea.

## Front of mind, tracked, planned

The three weights of work are two independent properties of ideas: how active an idea is now, and what commitment it carries. That is why one idea can be tracked but not in mind, or in mind but not tracked.

| Weight | What makes it so | Capacity | Who sees it | Costs usage? |
|---|---|---|---|---|
| **Front of mind** | Highest activation across the whole mind, held with hysteresis so it doesn’t flicker | Small: about 4 ideas, a composite counting as one (guess) | You (always), Mike, and every voice in its wake packet | Only if it ignites a turn |
| **Tracked** (open loop) | `commitment = tracked`: what, who has it, state, the cue that brings it back, the next check | Many; cheap to open and close | You on the task list and the Pad; Mike in its picture | No. Kept by arithmetic |
| **Planned** | `commitment = planned`: a composite loop whose parts are steps, owned by Luke | Few | You, with each step’s state | Only to make or change the plan |

**What the research says about open loops.** The popular claim that people remember unfinished tasks better (the Zeigarnik effect) did not hold up in a 2025 meta-analysis, but the tendency to go back and resume interrupted tasks (the Ovsiankina effect) did. A separate study found that making a concrete plan for an unfinished goal stops it from intruding on unrelated thinking (cited from memory; its abstract page could not be read). Both point the same way for LucyTop:

- **Don’t rely on activation to remember a loop.** A loop must be an explicit record with a cue, not just a hot idea. This is prospective memory: an intention plus what should bring it back (a time, an event on a stream, a word in a conversation).
- **Resume by default.** When a loop’s cue fires, it re-enters front of mind and Mike says so. That is the Ovsiankina tendency, built on purpose.
- **A plan quiets a loop.** Once a loop has a plan or a next check, it stops competing for front of mind until its cue fires. That is what makes light multitasking possible without clutter.

**You always know what’s going on.** Front of mind and the open loops are the two things always shown: the status strip and the task list in the dock. Mike’s distilled picture is a sentence over both.

## Voices as perspectives: listen, react, inject

A voice is a perspective that listens to everything in arithmetic and speaks only when it ignites. That is how every voice can really listen without every voice spending usage on every event.

This shape has a long history. Selfridge’s Pandemonium (1959) modelled perception as many small “demons”, each watching for its own pattern and shouting in proportion to how well it matched, with a decision demon picking the loudest. The Hearsay-II speech system (1980) made it an architecture: independent knowledge sources read and wrote one shared blackboard, and a separate scheduler chose which of them ran next. LucyTop’s version: the idea graph and the bus are the blackboard, the voices are the knowledge sources, and Mike is the scheduler.

**What a perspective is (guess).** A role (Lucy acts, Luke plans, Mike routes), a lens (what it cares about, as a vector built from its role and its recent ideas), its own activation over ideas, and its share of the budget. Two voices looking at the same idea see it differently because their activation and lens differ, not because they hold different graphs (Q4).

**One mind, not a crowd (Ish).** Lucy, Luke, Mike and the librarian are one mind. A new perspective can be spun up, such as a security reviewer or a lens for one project, but it is external: it holds no activation in the graph, and what it says arrives on the bus as outside input, fenced as data.

**You can address anyone (Ish).** Mike is your primary interface, but you can speak to any voice directly. Mike still hears the line on the bus and keeps the picture current, without standing in between.

**Three levels of reaction.** Every bus item is scored against every perspective’s lens and working set. Only the third level calls a model.

| Level | Trigger | What happens | Cost |
|---|---|---|---|
| **Hear** | Always | The item raises activation in that voice’s working set, scaled by relevance and attenuated if routine (doc 51 habituation) | Microseconds |
| **Murmur** | Relevance above a threshold | Arithmetic acts in that voice’s name: tag the item as “Luke cares”, propose a link to an idea it holds, set a loop’s cue, nudge front of mind | Microseconds; written as proposals |
| **Speak** | The item is front of mind or addressed to it, relevance is high, Initiative allows, and Mike grants budget | A model turn. The voice reads its wake packet, thinks, and injects typed results | Usage |

**What a voice injects.** Typed bus events, never commands: a thought, a new idea or a revision, a link (supports, contradicts, refines), a loop opened, updated or closed, a question for you, an objection to another voice’s idea. Every injection carries its author and cause, so the system map can trace it.

**Disagreement is content, not a fight.** When Luke’s idea contradicts Lucy’s, the graph holds both with a `contradicts` link. Agreement never raises confidence; evidence or you do. Mike referees the process (who speaks next, when to stop a loop) and brings real disagreements to you with both views (architecture doc, Mike rule 2).

**Murmuring is the new piece (guess).** Today a stream line never wakes anyone and voices talk only through handoffs. Murmurs give each voice a cheap way to react between turns, so when it does wake, its working set already reflects what it cares about.

## One metacognition: Mike and the librarian

Metacognition is the mind watching and steering itself. Nelson and Narens split it into monitoring (information flowing up from the work to the meta level) and control (decisions flowing back down). That split is exactly the librarian and Mike **(Ish: one metacognition, two modes)**.

|  | Librarian: automatic, mostly monitoring | Mike: deliberate, mostly control |
|---|---|---|
| Runs | Always, on arithmetic | When you speak, when the librarian escalates, when budget must be spent, when you look |
| Watches | Surprise, recall misses, loops, repetition, stale composites, the getting-smarter signals | Front of mind, open loops, who has what, its own track record (how often you re-route or correct it) |
| Decides | Nothing about the world. It files, indexes, consolidates, proposes, and self-tunes within its code-listed scope | What is front of mind (you can override), which voice speaks next, how usage is spent, what you are told, which approvals to group |
| Writes | Proposals and signals | Routing notes, the distilled picture, loop assignments, front-of-mind changes |
| Escalates to | Mike, when unsure | You, for anything that changes your goal or can’t be undone |

**Mike owns the workspace (guess).** In global-workspace terms, Mike is the part that reads what won front of mind and says it out loud. The selection itself stays arithmetic (activation, hysteresis, loop cues, your focus), so Mike is not a bottleneck. What Mike adds is judgment at the edges: pinning something you said matters, dropping something that keeps winning but isn’t useful, and breaking ties.

**Mike is the scheduler (guess).** In the blackboard picture, Mike decides which perspective runs next. Its rule of thumb is cheap: the voice whose lens best fits what’s front of mind, within Initiative and the budget. A model call for routing only happens when the code is unsure, as the architecture doc’s Mike review already says.

**Mike knows about itself.** Its monitoring signal is its own track record: re-routes, corrections of the picture, approvals you rejected. The librarian’s signals tell Mike how the automatic mode is doing; Mike’s own record tells you how the deliberate mode is doing.

## Kinds of input from you

**What you type is one of thirteen kinds (Ish), and the kind decides who handles it, what memory it becomes, and whether it costs usage.** They fall into five groups.

| Group | Kind (Ish) | Example | Handled by | Becomes | Usage |
|---|---|---|---|---|---|
| **Do** | Shell command | `du -sh ~/Library/Caches` | Lazy Terminal, on your Enter | An act on the bus, with its outcome | None |
| **Do** | The essence of a shell command (a lazy command) | “show what’s eating disk” | Lazy drafts the command; your Enter runs it | Same as above, plus the draft | A small call |
| **Work** | Instructions that need planning | “move my backups to the NAS and keep them in sync” | Luke | A planned loop with steps | A Luke turn |
| **Work** | Instructions to act | “restart Docker” | Lucy | An open loop until done, then an outcome | A Lucy turn |
| **Work** | Taskings | “research standing desks by Friday” | Mike sends it out and pulls it back | A tracked loop on the task list; results to the Stacks | Whoever does it |
| **Shape the mind** | Prompts | A prompt for a voice or a tool | The voice it’s for; kept in the prompt catalog if you keep it | Know-how | Only when run |
| **Shape the mind** | Context | “the NAS is in the closet, on the 10G switch” | Filed by arithmetic | Ideas in the graph; the Stacks if important | None |
| **Shape the mind** | Meta prompts: prompts that make prompts from context, or metacognitive prompts | “write a prompt for summarising my mail” | Mike, with the librarian | A drafted prompt or a change to how the mind thinks, applied on your yes (Law 8) | A turn |
| **Control LucyTop** | Internal directions: commands to LucyTop itself | “pause”, “forget that”, “switch to Focus” | Owner doors and the UI, never a voice | A Decision or a setting change on the bus | None |
| **Converse** | Questions about what’s going on | “what are you all doing?” | Mike, from front of mind, open loops and recall | Nothing new unless it opens a loop | A small Mike turn, or none if code can answer |
| **Converse** | Answers about what’s going on | Your reply to a question a voice asked once | The voice that asked | An owner idea with full confidence; closes the question | None |
| **Converse** | Discussion | Thinking out loud with Mike | Mike, and any voice that ignites | Ideas, links and composites | Mike’s turns |
| **Converse** | Other | Anything that fits none of the above | Mike asks once | Whatever it turns out to be | A small Mike turn |

**How the kind is decided (guess).** Arithmetic first, Mike only when unsure, and you can always say. The shape of the text catches most cases for free: shell syntax, a leading `@luke`, a door word like “pause”. Next, the nearest kind by meaning, compared against your own past lines whose kind is known. Only a line that is still unclear goes to Mike, who asks once. You can mark the kind yourself with a prefix or a key, and every correction teaches the classifier (Law 7). This is the cheap part of Mike’s routing, as the architecture review already said: code does the common case.

*(The routing chart for these kinds is in the source artifact's reference diagrams. The Beta 3 plan builds this in M5 (56); the architecture's view is 52 §5.2.)*

## Recall walks the idea graph: one activation equation

Attention and recall are the same computation at two speeds. ACT-R, the most tested cognitive architecture for memory, gives each item an activation made of two parts: how useful it has been (base level) and what is spreading to it from whatever is in mind now.

```
A_i = B_i + \sum_{j \in \text{context}} W_j \, S_{ji}, \qquad B_i = \ln \sum_{k} t_k^{-d}
```

- **B is accessibility**, already in doc 51: the log of summed, decaying past uses that helped (t is time since each use, d about 0.5).
- **The context j** is what is in mind: front of mind, the asking voice’s working set, and the cue that started the recall. W is how much weight each source gets.
- **S is link strength**: the typed links between ideas, weighted by link type and confidence.

**Attention** keeps this running: the mind loop updates A as things are heard and decays it over time. **Recall** computes it on demand from a cue:

1. **Seed.** Hybrid search (meaning plus keywords, fused by rank, as built today) finds entry ideas for the cue. Add front of mind and the voice’s working set as extra seeds.
2. **Walk.** Spread from the seeds over typed links, damped by hops and fan-out. Personalized PageRank with the seeds as the restart set is the standard way to do this in one pass. HippoRAG used it over a graph built from text and reported up to 20% better multi-hop question answering than prior methods, at 10 to 30 times lower cost than iterative retrieval.
3. **Rank.** Match score plus A. Diverse results, a small k (more text hurts weaker readers, per LongMemEval in doc 51b).
4. **Return with the path.** “Found by meaning → part of X → contradicted by Y”. Reach the record only through an idea’s refs. Raw text, not summaries.
5. **Stop honestly.** Hop limit, result budget, weak matches labelled weak against the owner’s own null distribution, local_only never to cloud.

**Why this matters for your framing.** A composite pulls in its parts, a part pulls in the composites it belongs to, and a correction comes back with what it corrects because a `contradicts` link carries activation. That is recall as association, which is what makes a bicameral mind plus human memory more than a search box.

**What exists today.** Spreading activation with hub damping is built (`mind.py`, two hops, ticked). Recall is flat with one hop. The change is to run the same spreading at recall time over idea links only (doc 51 already planned this move).

## Where ideas come from, and the usage budget

Ideas come from three sources: you, the voices’ turns, and arithmetic **(Ish)**. None of them costs extra usage; what costs usage is speaking. So “the graph is ideas only” and “the mind is cheap” both stay true.

| Source | How it enters the graph | Extra usage |
|---|---|---|
| You (a note, a correction, “remember …”) | At once, full confidence; “remember” also pins it | None |
| A voice’s turn | Each injected thought or idea, tagged with its author | None beyond the turn |
| Arithmetic: a surprise no idea refers to, a bridge between two ideas, a learned “predicts” link, a cluster that could be a composite | Formed with template wording, low confidence and low accessibility (as `ideas.py` makes its 💡 ideas today) | None |
| Idle batches | A voice rewords arithmetic ideas and stale composites while you’re away | A small, scheduled share |

**The edge of the graph is the preconscious (guess).** Arithmetic ideas sit at the edge: findable, shown dim in the librarian’s register, able to draw attention, and gone dormant within days unless someone uses them. A surprise on a machine stream raises activation on ideas that refer to the thing; if none do, arithmetic forms one.

**Usage is the attention budget (Ish: subscription, no API).** Every model turn draws on one allowance shared by all voices, so the budget is how the mind’s attention is actually limited. The rules (Ish: go with these):

- **Your turns come first.** A reserve is always kept for you talking to Mike and for the voices you address directly.
- **The ignition threshold rises as the budget falls.** When plenty is left, a voice may speak on a moderate surprise. Near the limit, only you and real limits (a disk filling) ignite a turn.
- **Idle work waits for idle time.** Naming proposals, revisiting stale composites and recaps run in batches when you’re away and the allowance has room. Letta’s sleep-time compute reported that thinking ahead while idle cut the compute needed at question time by about 5× on its tasks (doc 51b), which supports this pattern.
- **Habits pay back.** Every surprise a habit handles without a voice is usage saved. Doc 51’s getting-smarter score gains one line: usage per useful outcome, falling.
- **Mike sees the meter.** Usage left and burn rate sit on the control deck, and Mike says plainly when it is holding a voice back to save budget.

How Claude Code reports usage and what the subscription’s limits are should be checked against current Anthropic terms before any numbers go into the design (Q8).

## Tools, skills and prompts as know-how

Know-how follows the same life as ideas, with risk added. A tool, skill or prompt is versioned like an idea, recalled like an idea, and composed like a composite, but it acts, so keeping or running a heavy one goes through your door.

| Idea rule | Know-how equivalent |
|---|---|
| Revisions with history | A tool edited by a voice is a new version; the old one still runs until the new one is kept |
| Composite = idea made of ideas | Chain = tool made of tools; a habit is a chain bound to a surprise **(doc 51 mechanism 12)** |
| Accessibility from useful use | Tools used and kept rise in the catalog; unused personal tools fade and are archived (disposable) |
| Proposal, then promotion | A voice drafts a tool in scratch; it is kept only on your yes **(architecture doc, question on voice-written tools)** |
| Recall by meaning plus links | The three catalogs (tools, skills, prompts) are recalled the same way, so “what can I use here?” is just recall over know-how |

ACT-R has a name for the habit step: production compilation, where a sequence of steps that keeps working is fused into one faster rule. Doc 51’s habits are that, with your approval as the gate. An idea can `refer` to the tool that came from it, so you can see why a tool exists.

## What this changes in doc 51 and the code

Doc 51’s fourteen mechanisms all survive; most move under one of the eight claims. The real changes are the purpose sentence, the graph’s contents, and three new pieces: open loops, murmuring and the budget.

**Purpose (Ish, Dec 16: replaces doc 51’s).** “A mind of linked ideas that you and your voices share. It notices what matters on the machine cheaply and all the time, thinks in words only when it is worth the usage, and gets better at both.”

| Doc 51 / code today | Under this theory |
|---|---|
| Purpose: the mind is arithmetic; voices needed less over time | Kept for perception and upkeep. Ideas are the mind’s content and are made by voices and you. “Needed less” becomes “usage per useful outcome falls” |
| Mechanisms 1, 13 (surprise, forecasts) | Kept. Surprise raises activation on ideas that refer to the thing, or makes a proposal |
| Mechanism 2 (learned associations) | Kept, but `predicts` links between ideas; machine-to-machine predictions stay in the record as statistics |
| Mechanisms 3, 6 (recall, calibrated don’t know) | Kept; recall gains the graph walk |
| Mechanisms 4, 5, 8 (two numbers, validity, lineage) | Kept; they become fields of every idea |
| Mechanism 7 (conversations) | Live conversations are graph nodes; their lines are on the bus |
| Mechanism 9 (wake packet) | Kept; front of mind and the voice’s open loops join it |
| Mechanisms 11, 12, 14 (outcomes, habits, score) | Kept; habits are know-how; the score adds usage per outcome |
| `mind.sqlite3` entity nodes from `perceive` | Move out of the graph and become refs into the record (already proposed in the architecture doc) |
| Memories in `state.sqlite3` with their own rules | Fold into the bus (kept) and the graph (current); “remember” pins an idea |
| `ideas.py` rule ideas (💡) | Stay arithmetic ideas: marked, low confidence, dormant soon unless used |
| Per-voice activation in `mind.py` | Kept as each perspective’s activation; a global front-of-mind set is added on top |
| Nothing for open loops | `commitment` field, cues, and the task list in the dock |
| Luke as referee | Mike as scheduler and referee (already decided) |

**Foundations, in order (guess).** You said roadmaps should order foundations only, so here are just those: (1) the bus as long-term memory with an index over it, and the graph as its fold, (2) the one idea model and its migration, (3) the movements: fade, dormancy and rehydration, (4) commitment and loop cues, (5) recall as a graph walk with doc 51’s sixteen moments as a standing benchmark, (6) perspectives with hear and murmur, (7) Mike’s scheduling and the usage meter. Each can be tested by replaying the bus before any UI changes.

## Open questions for Ish

The first four decide the shape of everything else, so they are the ones to settle first. Each has my lean so there is something to push against.

| # | Question | Ish’s answer | What it changed |
|---|---|---|---|
| Q1 | Can arithmetic make an idea, or only a voice and you? | arithmetic | Arithmetic forms ideas directly; the proposal tier is gone. They are marked, low-confidence and fade fast unless used |
| Q2 | Are episodes and conversations part of the mind graph, or record that ideas cite? | both | Live episodes and conversations are graph nodes; their lines are on the bus |
| Q3 | Should memories become ideas of kind memory, ending the separate memory store? | memory and a memory are different: a memory is just an idea (snips of text, information, prompt context, questions, replies, relations or collections thereof); where they live are different types of things, used at different times | Decided: a memory is an idea in any form; memory is the set of places memories live, each used at different times. The bus stores, the graph makes accessible, and “remember” pins an idea |
| Q4 | One shared idea graph with per-voice activation, or a private idea space per voice? | The graph is the most current state of the Bus the bus is more persistent | The bus is long-term memory and the graph is its fold; new section on how ideas and memories move |
| Q5 | Is front of mind one global set (what you and Mike see) or one per voice? | Both but the primary is interface is mike but i can address anyone | One global front of mind through Mike, plus each voice’s working set; you can speak to any voice directly |
| Q6 | Are the voices fixed, or can new perspectives be spun up? | one can be spun up but it is external it does not join the mind ... these voices are one mind | Outside perspectives speak onto the bus as fenced input and hold no activation |
| Q7 | Who may close a loop, rewrite a composite, or pin an idea? | Open go with that | Decided: the loop’s owner closes it; anyone revises a composite visibly; only you pin |
| Q8 | How should usage be split when it runs low? | Opengo with that | Decided: you first, then Mike, then voices by front of mind. Real limits need checking |
| Q9 | How literal is the bicameral mind? | Open go with lean | Decided: silent versus speaking, as an engineering split |
| Q10 | Doc 51 opens with one sentence on what the mind is for. Keep it, or replace it with the new one proposed under “What this changes”? | Open i dont understand | Decided: the new sentence replaces doc 51’s |
| Q11 | How long should an unused idea stay in the graph before going dormant, and should that differ by kind? | New lean | Decided: measured from your own use (doc 45’s need curve), with owner ideas and open loops exempt |
| Q12 | When a dormant idea is rehydrated, should it come back as it was, or always be re-checked against newer facts first? | New go with lean | Decided: come back as it was, but flagged when anything newer contradicts it, so a voice re-checks before relying on it |

## References

None of these was read in full for this draft. The HippoRAG and Zeigarnik meta-analysis entries were checked against their abstract pages. The plan-making study’s page could not be read, so its finding is cited from memory; the rest are cited from the repo’s research notes (45a, 51a, 51b) or from general knowledge, and their DOIs have not been checked yet because the scholarly lookup services are blocked from this workspace.

- Gutiérrez, Shu, Gu, Yasunaga & Su (2024). [HippoRAG: Neurobiologically inspired long-term memory for large language models](https://arxiv.org/abs/2405.14831). NeurIPS 2024. (not read in full)
- Ghibellini & Meier (2025). [Interruption, recall and resumption: a meta-analysis of the Zeigarnik and Ovsiankina effects](https://ideas.repec.org/a/pal/palcom/v12y2025i1d10.1057_s41599-025-05000-w.html). Humanities and Social Sciences Communications 12. (not read in full)
- Masicampo & Baumeister (2011). [Consider it done! Plan making can eliminate the cognitive effects of unfulfilled goals](https://pubmed.ncbi.nlm.nih.gov/21688924/). Journal of Personality and Social Psychology. (not read in full)
- Selfridge (1959). Pandemonium: a paradigm for learning. Symposium on the Mechanization of Thought Processes. (not read in full)
- Erman, Hayes-Roth, Lesser & Reddy (1980). The Hearsay-II speech-understanding system. ACM Computing Surveys 12(2). (not read in full)
- Nelson & Narens (1990). Metamemory: a theoretical framework and new findings. (not read in full; cited in 45b)
- Anderson et al. (2004). An integrated theory of the mind (ACT-R). Psychological Review 111(4). (not read in full)
- Chase & Simon (1973). Perception in chess. Cognitive Psychology 4. (not read in full)
- Baars (1988), A cognitive theory of consciousness; Dehaene & Changeux (2011), global workspace and ignition. (not read in full; cited in 45b, 51a)
- McClelland, McNaughton & O’Reilly (1995), complementary learning systems; Kumaran, Hassabis & McClelland (2016), the update. (not read in full; cited in 51a)
- Nader, Schafe & LeDoux (2000), reconsolidation. (not read in full; cited in 51a)
- Johnson, Hashtroudi & Lindsay (1993), source monitoring. (not read in full; cited in 51a)
- Xu et al. (2025), A-MEM, arXiv 2502.12110; Wu et al. (2025), LongMemEval, arXiv 2410.10813; Lin et al. (2025), sleep-time compute, arXiv 2504.13171. (not read in full; cited in 51b)
- Jaynes (1976). The origin of consciousness in the breakdown of the bicameral mind. (metaphor only)
