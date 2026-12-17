# 60a · Run record for doc 60 (cohesion review)

This is the method layer behind doc 60, kept apart so none of it leaks into the design. Format follows 43a.

## Sizing
- **Run chosen:** charter, then three critical passes (options, value, risk), then a referee step. The full six-lens panel was not run.
- **Why:** the stakes are high. The docs drive a coding agent across 11 milestones, and storage and forget are hard to undo once data has moved. The work also spans several dimensions: messages, the idea model, durability, forget and the doc set. But the work was review and reconciliation, not choosing between whole strategies, so a full panel and a wargame would have cost more than they bought.
- **Blinding:** the risk pass ran as a separate agent. It was given the raw docs only, not this thread's findings. The options and value passes ran in the main thread. The two finding sets were compared at the referee step.

## Charter (short form)
- **Situation:** five threads wrote 52 to 57 in two days. Three were still writing (storage spec 57, PRD 58, TRD 59), and a fourth is choosing the stack.
- **Mission:** find the concerns in the architecture and fix them so the documents agree with each other and with the theory. The architecture must be light, fast, robust and durable, and built from ideas and connections. **In order to** give the coder a design it can't misread into monolithic text, contextless statements or lost data.
- **Prohibitions:**
  - Do not change the Laws.
  - Do not record a proposal as an owner ruling.
  - Do not edit 57, 58 or 59 while their threads are writing them (send fixes instead).
  - Do not pick the stack (the stack study does).
  - Do not default the safety-relevant question of how runaway loops stop.
- **Escalation (raise immediately):** anything touching owner doors, forget or the safety budgets.

## Interrogation
- **Ish's present?** No: the owner was away. Defaults were flagged in doc 60 §8 instead of asked one at a time.
- **Blocked and elevated, not defaulted:** how runaway loops stop. It is safety-relevant and touches the owner's no-hard-caps ruling, so it went on a decision card. The owner chose circuit breakers (the recommended option) at 02:31Z.
- **Flagged defaults:**
  - front-of-mind capacity 4, with the strip showing 3 (dropped: the owner had already made it a dial);
  - forget does not reach off-machine copies for Beta 3;
  - whatever stack wins must meet 60 §3.3–3.8.

## Findings, by pass
- **Options pass (main thread).** Contracts can be fixed without fixing the stack. The transactional outbox makes the durable log swappable (SQLite now, a server later). Two lanes settle the `state.changed` contradiction.
- **Value pass (main thread).** The owner's "ideas and connections" ask is best met with existing machinery: the grammar-of-thought `form`, `may_act`, the narratives and the reply marks. Each becomes a field or a delta block, not a new system.
- **Risk pass (separate agent, blinded).**
  - **Most likely misreading:** whole replies stored as ideas (56 M3's "any snippet … a reply", 52 §10.7).
  - **Most dangerous misreading:** "no hard caps" read as deleting the safety budgets (56a, 56 M5, 57 rule 7), against invariant 8.
  - **Other findings:**
    - `synchronous=NORMAL`, with no `fullfsync`, against the power-cut test;
    - 5 ms p99 against 50 ms batching;
    - the SQLite version floor;
    - the `ATTACH` limit;
    - the id sequence kept in a second file;
    - the single writer process;
    - `state.changed` on or off the machine bus;
    - two envelope dialects;
    - nullable `cause` and `source`;
    - forget deleting acts;
    - byte-for-byte replay;
    - capacity 3 or 4;
    - over-engineering;
    - the M1b test scope.

## Referee
- **Both sets agreed (kept):** monolithic ideas, contextless statements, the dialects, the lanes, replay.
- **Found only by the risk pass (kept, and the most valuable part of the run):**
  - `fullfsync`;
  - the SQLite version floor;
  - the `ATTACH` limit;
  - the id sequence in a second file;
  - forget deleting acts;
  - the safety-budget misreading.
- **Found only by the main thread (kept):** the wake packet as a block of text, the signal-versus-idea split, the doc map.
- **Rejected or softened:**
  - The risk pass's frame cut ("cut subscriptions, murmur, the scheduler entirely"). The owner explicitly asked for the conversational pub/sub, so it was softened to the lightest form first, with each heavier piece earning its place by measurement (60 §3.10).
  - "Keep `publish` synchronous through M2" was folded into the outbox design instead.

## Frame review
- **The question asked from outside:** is this the right problem? The owner's concrete pains were memory sharing an eviction budget with machine state, and no backups. Both are fixed early (60 §3.6 item 7, 57 M1b).
- **The answer:** the larger event-sourced design is the owner's own theory (55), not something that arrived by accident, so it stays. It must not be built ahead of measurement.
- **Not yet done:** a reviewer who wrote none of these docs should still read 60. The owner is the natural one.

## Read-back
- **Not done for doc 60 itself.** The coder's read-back is built into 56a's step 1 (restate the goal and tests). 56a now names 60 as a source, so the next milestone's restatement is the check.

## Conformance gaps
- **Lenses:** only three passes ran, and only one of them was blinded.
- **Wargame:** none was run.
- **Effect measures:** they are set in 60 §7 but not yet assessed. The first assessment is at the M3 test point.

## Later ruling (Dec 17, 02:49Z)

Ish chose "Build all of it now, on" on the architecture thread's card (57 §17 Q5). This overturns the review's lightest-form recommendation for murmur, the scored scheduler, PPR and per-idea context vectors (finding 14). Doc 60 §3.10 now lists them as built now, each with dials and gauges, and the M0 harness tunes them instead of gating them. The recommendation was the analyst's; the choice was the owner's, as the method requires.
