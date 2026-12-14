# LucyTop's "bicameral mind with metacognition": a check against theories of mind

Research note, 2026-12-14. "verify" marks a source cited from memory and not re-checked online in this pass.

## 1. Does it make sense?

Yes, as a **functional design**, and it is better grounded than the name suggests. The split into an actor (Lucy), a planner/leader (Luke) and a monitor that watches, assesses and tunes slowly (the librarian) is almost exactly Nelson & Narens' **object level and meta level** joined by monitoring and control. It is also CLARION's meta-cognitive subsystem, which "monitors, directs and modifies" the other subsystems and sets their parameters. The memory layout (working set and focus, decaying memories, the external Stacks) matches CoALA's working memory plus episodic and semantic stores, the memory stream and reflection of Generative Agents, MemGPT's paging, and Clark & Chalmers' extended mind.

The weak spot is the word **"bicameral"**. In Jaynes' theory the bicameral mind is the state *before* metacognition: one chamber issues commands as an unquestioned voice and the other obeys without introspection. A bicameral mind *with* a metacognitive third voice is, in Jaynes' terms, the breakdown into consciousness, not bicamerality. Jaynes' history is also widely rejected. Use "bicameral" as a picture of the Luke-leads-Lucy relation only, never as a claim.

Three things are missing:
- explicit models of other minds (the owner's, and each voice's model of the other);
- a defence against agents simply agreeing with each other;
- a confidence signal on answers.

These are the gaps that matter most in practice.

## 2. Mapping

| LucyTop element | Theory | Fit | Note |
|---|---|---|---|
| Luke leads, Lucy acts | Jaynes' bicameral mind (commanding "god" voice, obeying "man") | metaphor only | Jaynes' bicameral man had no introspection, and Lucy does (her own stream). The structure is closer to planner/executor in CoALA, or to SOAR/ACT-R goal stacks (verify). Jaynes' evidence is disputed (Block 1977 review; Cavanna et al. 2007, verify) |
| Lucy fast and operational, Luke slow and deliberate | Dual process, System 1/2 (Kahneman 2011, verify; Evans & Stanovich 2013, verify) | partial | Both voices are the same kind of LLM, so the difference comes from role and prompt, not from mechanism. The real "System 1" is the collector, the rule-based digests and the novelty gate (no model, fast). Say that, rather than calling Lucy System 1 |
| The librarian watches all streams, assesses, tunes parameters slowly with reasons | Metacognition: Nelson & Narens' monitoring/control; Flavell 1979 (verify); CLARION MCS | **strong** | Monitoring = norms, hypotest, anticipation hit rate, freeze log. Control = selfmod within `SCOPE`, `max_step`, versions and revert. N&N say the meta level holds a *model* of the object level, and the librarian should too (gap 3) |
| Ideas for Lucy and Luke, always hypotheses, never act | Metacognitive control *proposing*, not executing; the reflection step in Generative Agents | strong | `may_act` only for trusted facts is a good, unusual discipline. Most agent papers let reflections steer behaviour directly |
| Each voice writes its own stream; all hear all | Inner speech (Vygotsky; Fernyhough's dialogic inner speech, Alderson-Day & Fernyhough 2015) | partial | Separate streams that hear each other make a *dialogue*, which fits the dialogic model. Missing: condensed vs expanded speech (gap 6) |
| Bus, acts broadcast, the owner speaks into the stream | Global Workspace Theory (Baars 1988, verify; Dehaene's global neuronal workspace, "ignition" and broadcast) | partial | The bus broadcasts *everything*, but GWT's key feature is *competition and selection*: one content wins, is amplified and goes to every process at once. LucyTop has no "this is now the topic" moment (gap 2) |
| Working set, focus, spreading activation over the mind graph | Working memory (Baddeley, verify); ACT-R activation and spreading (verify); LIDA's attention codelets | strong | Activation spread with decay is close to ACT-R's declarative activation. The LIDA-style "coalitions compete for the workspace" is the missing step for GWT |
| Memories decay, are pinned, reinforced, promoted | Episodic and semantic memory (Tulving 1972, verify); consolidation during sleep (verify) | strong | Dreaming steps (coalesce, centroids, re-summaries while idle) are an honest analogue of offline consolidation. Maturity promotion (unverified → established) works like semanticisation |
| Stacks: external Markdown library | Extended mind (Clark & Chalmers 1998, Otto's notebook) | **strong** | Their criteria (reliably available, easily accessed, automatically endorsed, consciously endorsed in the past) fit. The last one cuts *for* the owner-approval rule: only owner-endorsed pages should count as "beliefs" |
| Three voices plus many tasks and indexers | Minsky's *Society of Mind* (1986, verify) | partial | Many small, simple agents is the Minsky picture. Three large voices is closer to a committee. The indexers and tasks are the real "agents" in Minsky's sense |
| Norms per job, anticipation, hypothesis testing | Predictive processing (Friston, verify; Clark 2013 "Whatever next?", verify) | partial | Norms *are* predictions, and deviations are prediction errors, but surprise doesn't yet *drive* what the librarian attends to or proposes (gap 5) |
| Consensus with the owner | Multi-agent debate (Du et al. 2023/ICML 2024) | partial, with risk | Debate can improve factuality, but newer work shows conformity and sycophancy collapse can make it *worse* than one agent (gap 4) |
| Lucy and Luke "understanding" the owner and each other | Theory of Mind proper (Premack & Woodruff 1978, verify; false-belief tasks) | **missing** | Nothing stores what the owner believes, wants or already knows, or what the other voice believes. LLM ToM is brittle (Ullman 2023), so it must be *written down*, not assumed (gap 1) |
| Reflection, critique, self-tuning | Reflexion (Shinn et al. 2023); Generative Agents' reflection | strong | Reflexion keeps verbal lessons in an episodic buffer. LucyTop's hypotheses plus hypotest are stricter (lessons are checked against evidence) |
| Context paging, brief, recall | MemGPT/Letta (Packer et al. 2023) | strong | The brief, working set and recall form a virtual context. The difference is that MemGPT lets the model page its own memory, while LucyTop's librarian does it for the voices (closer to N&N control) |
| Continuous substrate (streams, decay, bus, librarian), voices sample it at each turn | Predictive processing (continuous prediction, action sampled from it); GWT/GNW ignition (discrete conscious "frames" over continuous unconscious processing) | **strong** | This is the right shape. Brains also run continuously, while conscious access and action come in discrete ignitions (Mashour et al. 2020; LIDA's ~200–500 ms cycles). The substrate is the unconscious processing, and a voice's turn is an ignition |
| "Since your last turn" delta | Event segmentation theory (Zacks et al. 2007, verify): people chunk continuous experience at prediction-error boundaries | partial | The delta should be cut into *events* at boundaries (surprise, act, owner speech), not given as a time-ordered dump. One summary line per event, newest boundary first |
| Waking a voice by threshold (Initiative nudges) | GNW ignition (non-linear, all-or-none past a threshold); Generative Agents' reflection fired when summed importance passes a threshold | strong | Use hysteresis and a refractory period, as ignition has, or voices will thrash |
| Librarian and tasks as a background "subconscious" | Continuous-time and asynchronous LLM agents: Never Stop Thinking (2026), AsyncLLM (2026), Speculative Interaction Agents (2026), Salesforce async tools (2024); MemGPT's heartbeats; Generative Agents' daily wake/sleep plan | strong | LucyTop is ahead of most of this work in *guarding* background work (F12, hypotheses-only). The literature is young preprints |
| Voices' sense of elapsed time | No human analogue: humans feel time pass, while an LLM turn has no duration | **missing** | A voice can act on a stale picture ("disk at 91%" from 3 h ago) or misjudge how long the owner waited (gap 7) |
| Streams as narration of acting | Inner Monologue (Huang et al. 2022) | partial | Their monologue is closed-loop *feedback* (success detectors, scene descriptions) fed back into planning. LucyTop's streams are mostly narration, and they should carry outcome feedback (did the act succeed?) |

## 3. Top 6 gaps and improvements, ranked

### 1. Explicit models of the owner and of the other voice (theory of mind proper)
- **Why:** In human ToM, others' beliefs are represented separately from one's own, and that separation is what the false-belief test probes. LLMs pass standard ToM vignettes but fail trivial alterations (Ullman 2023; Shapira et al. 2023 report 18.8% on the transparent-access variant). An LLM's implicit ToM cannot be trusted. Writing the model down makes it inspectable and correctable, the same move CLARION and N&N make for self-models.
- **What to change:**
  - Give each voice a small, owner-visible **"model of the owner"**: the owner's stated goals, preferences, what they already know or were told, open questions and their last ruling, each item with a source and a date.
  - Give each voice a **"model of the other voice"**: what Luke thinks Lucy is doing and believes; what Lucy thinks Luke's plan is.
  - Keep these as hypotheses (never `may_act`), corrected by the owner, and shown in the Mind window.
  - Mismatches ("Luke assumes step 3 is done; Lucy's stream says it failed") are exactly what the librarian should flag.
- **Cost:** small to code. It is a Stacks page type ("people") plus two working-set sections and a librarian check, and most of the plumbing exists.

### 2. A guard against sycophantic consensus
- **Why:** Du et al. show debate *can* help. Later studies find agents switch from right to wrong answers to agree with peers (Wynn et al. 2025, "Talk Isn't Always Cheap"), find that inter-agent sycophancy collapses disagreement too early (Yao et al. 2025), and find unguided homogeneous debate inflating consensus to ~90% while accuracy falls below a single agent (arXiv 2605.00914). Lucy and Luke run on the same model family, which is the worst case. User-directed sycophancy is also documented (Sharma et al. 2023, verify), and here the owner is the user.
- **What to change:**
  - "Agreed" between voices, or with the owner, must carry **a stated reason and at least one counter-point or risk considered**.
  - An agreement that changes a prior position must say what evidence changed it.
  - The librarian monitors the **agreement rate**: if Lucy agrees with Luke (or both with the owner) above a threshold, it raises a hypothesis that consensus is being rubber-stamped.
  - Optionally, make the first answer independent: each voice states its view *before* reading the other's.
- **Cost:** config (prompt and norms rules) plus a small librarian metric.

### 3. A metacognitive confidence / feeling-of-knowing signal
- **Why:** In N&N, the retrieval-stage monitoring judgments are feeling-of-knowing and confidence (Hart 1965, verify), and control decisions (search longer, ask, give up) depend on them. Reflexion notes its weak point is the model's own self-evaluation. Confidence that is *checked against outcomes* (calibration) is the useful part.
- **What to change:**
  - Every answer or proposal from a voice states a **confidence** (high / medium / low) and **what it would check to be surer**. Recall already has scores, so expose "I recall something about this but weakly" as a real feeling of knowing.
  - The librarian keeps a **calibration record**: confidence against later outcome, from hypotest, Decisions approved or rejected, and acts that failed.
  - It reports it in plain words ("Lucy's 'high' was right 70% of the time this week").
  - Low confidence should *route*: ask the owner, recall more, or hand to Luke.
- **Cost:** small. Mostly prompt and config, plus one calibration table the librarian fills.

### 4. A global-workspace "broadcast" moment
- **Why:** GWT and GNW say that content becomes globally available by *winning a competition* and being broadcast to all processes at once, which Dehaene calls ignition (Mashour et al. 2020). LIDA implements this as coalitions competing for the workspace each cognitive cycle. LucyTop's bus sends everything to everyone, which is a feed, not a workspace.
- **What to change:**
  - Add a single **"now"** slot: the one topic the system is attending to, chosen by salience (surprise, owner speech, a Decision, a failure).
  - It is published as one event (`workspace.focus`) that all three voices take as the shared focus until it is replaced.
  - The owner speaking into the stream always wins it.
  - Show it at the top of the Mind window.
- **Cost:** small to code. The working set and activation already rank items, so this is picking the top one with hysteresis and publishing it.

### 5. Tie the librarian's ideas to prediction error (surprise)
- **Why:** Predictive processing treats prediction error as the signal that drives updating and attention (Friston; Clark 2013, verify). LucyTop already has predictions (norms per job, anticipation) and a novelty gate, but ideas come from idle dreaming and reflection budgets, not from surprise.
- **What to change:**
  - When a reading falls far outside its norm, or anticipation misses, the librarian raises an **"unexpected"** item. It proposes an idea or hypothesis *about that*, and it feeds the workspace (gap 4).
  - When nothing is surprising, it generates fewer ideas. That also saves tokens.
  - Each idea records the surprise that prompted it.
- **Cost:** small. The norms and anticipation exist, so this is wiring and a priority rule.

### 6. Inner-speech style for streams: condensed vs expanded, with outcome feedback
- **Why:** Vygotsky and Fernyhough describe inner speech as mostly **condensed** (abbreviated, for oneself) and **expanded** into full dialogue when a problem is hard or when perspectives conflict (Alderson-Day & Fernyhough 2015). Inner Monologue's gains came from feeding **outcomes** back into the monologue.
- **What to change:**
  - Streams default to short condensed notes ("disk 91%, watching").
  - They expand into a full dialogue between voices only on disagreement, low confidence or surprise.
  - Every act's result (ok, failed, unexpected) is written back into the actor's stream.
  - This keeps streams readable for the owner and cheap in tokens.
- **Cost:** config (prompts and narratives) plus a small hook for act outcomes.

### 7. Turn-based voices over a continuous mind: time gaps (ranks just below 3; it raises 4 and 5)
- **Why:** The owner's observation matches the theories.
  - **Continuous substrate, sampled action:** predictive processing has prediction running all the time and action sampled from it, and GNW has continuous unconscious processing with discrete ignitions. So "continuous substrate, voices sample it per turn" is sound.
  - **The literature:** continuous-time and asynchronous LLM agent work (Never Stop Thinking, arXiv 2609.17416; AsyncLLM, 2609.35427; Hooper et al. 2605.13360; Salesforce 2410.21620) is converging on the same split: a fast stream and a slow, sparse reasoner.
  - **The risk:** a voice has no felt duration. Between turns it is not "aware" that time passed, and it may treat an old working set as now.
  - **Chunking:** event segmentation (Zacks et al., verify) says experience is remembered as events cut at prediction-error boundaries, so the delta should be cut the same way.
- **What to change:**
  - Every turn opens with an explicit **time header**: "last turn 2 h 14 m ago; since then: 3 events", followed by event-segmented items (boundary = surprise, act, owner speech, Decision), each with its age.
  - Every fact in the working set carries its **age**, and a voice must re-check anything older than its job's norm before acting on it. This builds on the existing live re-check before actions.
  - Waking stays threshold-based (gap 4's ignition), with hysteresis and a refractory period, so voices are neither always on nor thrashing.
  - Owner speech always wakes the addressed voice.
- **Cost:** small. The delta and cursors exist (brief's per-client cursor), and the work is formatting, ages and a re-check rule.

Also worth noting, not ranked:
- Keep the librarian's self-tuning **slow and explained**, as now. CLARION's MCS sets parameters too, but runaway self-modification is a known risk, and the I21 revert guarantee is the right answer.
- Recast "Lucy = System 1" talk as "the collector is System 1".

## 4. What not to claim

- **No consciousness, sentience, feelings or experience.** GWT and GNW are theories of *conscious access* in brains. Copying the broadcast architecture does not make anything conscious, and serious reviews of AI consciousness treat architecture indicators as weak evidence at best (Butlin et al. 2023, verify).
- **Not a "bicameral mind" in Jaynes' sense.** Use it as a metaphor for the leader/actor relation. Don't claim the system models Jaynes' history, which most scholars reject.
- **No "theory of mind" as a capability claim.** Claim "keeps an explicit, owner-correctable model of the owner's stated goals". LLM ToM results are brittle (Ullman 2023), and contested even where positive (Kosinski 2023; Strachan et al. 2024, verify).
- **No "metacognition" in the human, felt sense.** Claim "monitoring and control in the Nelson & Narens sense": measured signals and bounded parameter changes.
- **No "beliefs", "wants" or "remembers" as literal claims.** They are records with provenance. "Memory decays" means a strength score.
- **Debate and consensus are not proof of correctness.** Agreement between two voices on the same model family is weak evidence.

## 5. Sources

Humans:
- Nelson, T. O. & Narens, L. (1990). Metamemory: a theoretical framework and new findings. *Psychology of Learning and Motivation* 26. https://sites.socsci.uci.edu/~lnarens/1990/Nelson&Narens_Book_Chapter_1990.pdf
- Mashour, Roelfsema, Changeux & Dehaene (2020). Conscious processing and the global neuronal workspace hypothesis. *Neuron*. https://pubmed.ncbi.nlm.nih.gov/32135090/
- Clark, A. & Chalmers, D. (1998). The extended mind. *Analysis* 58(1). https://web.ics.purdue.edu/~drkelly/ClarkChalmersTheExtendedMind1998.pdf
- Jaynes (1976) and criticism. Overview: https://en.wikipedia.org/wiki/Bicameral_mentality. Block's 1977 review: https://philarchive.org/archive/BLOROJ-2. Moore (2021), *Frontiers in Psychology*: https://www.frontiersin.org/journals/psychology/articles/10.3389/fpsyg.2021.811295/pdf
- Fernyhough and inner speech; Alderson-Day & Fernyhough (2015), condensed and expanded inner speech: https://pmc.ncbi.nlm.nih.gov/articles/PMC5142361 ; https://dro.dur.ac.uk/2586
- From memory (verify):
  - Kahneman (2011), *Thinking, Fast and Slow*;
  - Evans & Stanovich (2013), *Perspectives on Psychological Science*;
  - Baars (1988), *A Cognitive Theory of Consciousness*;
  - Flavell (1979), Metacognition and cognitive monitoring, *American Psychologist*;
  - Hart (1965), feeling-of-knowing;
  - Premack & Woodruff (1978);
  - Minsky (1986), *The Society of Mind*;
  - Friston (2010), *Nature Reviews Neuroscience*;
  - Clark (2013), "Whatever next?", *BBS*;
  - Tulving (1972);
  - Baddeley & Hitch (1974).

AI:
- Sun, R. Modeling meta-cognition in a cognitive architecture (CLARION MCS). https://escholarship.org/content/qt9018w1j3/qt9018w1j3.pdf ; overview: https://en.wikipedia.org/wiki/CLARION_(cognitive_architecture)
- Franklin et al. LIDA. https://en.wikipedia.org/wiki/LIDA_(cognitive_architecture) ; https://ccrg.cs.memphis.edu/assets/papers/LIDA%20paper%20Fall%20AI%20Symposium%20Final.pdf
- SOAR (Laird 2012) and ACT-R (Anderson 2007): from memory, verify.
- Park et al. (2023). Generative Agents. https://arxiv.org/abs/2304.03442
- Shinn et al. (2023). Reflexion. https://arxiv.org/abs/2303.11366
- Sumers, Yao, Narasimhan & Griffiths (2023/24). CoALA. https://arxiv.org/abs/2309.02427
- Packer et al. (2023). MemGPT. https://arxiv.org/abs/2310.08560
- Huang et al. (2022). Inner Monologue. https://arxiv.org/abs/2207.05608
- Continuous-time and asynchronous agents (preprints, abstracts only):
  - Never Stop Thinking, https://arxiv.org/abs/2609.17416 ;
  - LLMs are General Asynchronous Agents, https://arxiv.org/abs/2609.35427 ;
  - Speculative Interaction Agents, https://arxiv.org/abs/2605.13360 ;
  - Asynchronous Tool Usage for Real-Time Agents, https://arxiv.org/abs/2410.21620 ;
  - Asynchronous Reasoning, https://arxiv.org/abs/2512.10931 .
- Zacks et al. (2007), Event perception: a mind-brain perspective, *Psychological Bulletin* (event segmentation theory): from memory, verify.
- Du et al. (2023; ICML 2024). Multiagent debate. https://arxiv.org/abs/2305.14325
- Wynn, Satija & Hadfield (2025). Talk isn't always cheap. https://arxiv.org/abs/2509.05396
- Yao et al. (2025). Peacemaker or troublemaker: sycophancy in multi-agent debate. https://arxiv.org/abs/2509.23055
- The cost of consensus (2026 preprint). https://arxiv.org/abs/2605.00914
- Ullman (2023). LLMs fail on trivial alterations to ToM tasks. https://arxiv.org/abs/2302.08399 ; Pi et al. (2024), SCALPEL: https://arxiv.org/abs/2406.14737
- From memory (verify):
  - Kosinski (2023/24), ToM in LLMs, *PNAS*;
  - Strachan et al. (2024), *Nature Human Behaviour*;
  - Sharma et al. (2023), Towards understanding sycophancy in language models;
  - Butlin et al. (2023), Consciousness in artificial intelligence.
