# LucyTop: today and the end state

> **Updated by `23_Direction_Decisions.md` (Dec 13); where they conflict, 23 wins.** Not yet redrawn here: Lucy Control rebuilt as one view with sections (Decisions, Running, Activity, AI, Models·GPU, Context, Knowledge, Settings, Plans) and an always-visible leaf pane with live views; Home's center as a grid of live tiles; Lucy (acts, F4) and Luke (advises, F9) sharing the AI column; one Decisions list over one action lifecycle; F12 global pause; drafts only, forever (no auto-apply or auto-rollback); the task runner as its own process; providers claude, ollama, openai-compatible now, codex, gemini and opencode later as plugins; local Linux support after plan 20; memories are records kept when novel, shortcuts are approved Decisions.
>
> **Superseded in part by 51 / 23 (Dec 14):** the mind's design is doc 51 (purpose: cheap emergent intelligence that reacts in real time to machine events; the mind is the intelligence, language models its voices). Luke is "Luke · plans" and leads Lucy's work (was "advises"); two numbers, accessibility and confidence, replace memory strength and maturity; the owner's forget erases the item and everything derived from it (was archive); the Laws of LucyTop (48) come first.

> **Stage 3, part 1 built (plan 19, Dec 13):** the activity journal and episodes (dashboard, Lazy, Lucy Claude hooks and MCP, collector change references, Control settings), the event bus (`bus.sock` served by the collector; subscribers fall back to polling the outbox), and the LLM gateway with profiles, the `claude` adapter and `llm_calls` usage; Control's Services & Tasks has Journal and Event bus rows. Verified end to end on a scratch layout (`08` §6, "Stage 3, part 1"). The rest of stage 3 is plan 20: the task runner, Decisions, F12 pause, the tool catalog, the ollama and openai-compatible adapters, the **AI view** (AI Wiring, moved from plan 19) and **removing the root shims** (moved from plan 19, after a read-only check of live pane commands).

Purpose: check that the work in progress is heading to the right end state. Source of truth: design `08_Working_State_Design.md` (stages 0–6), architecture `10_Architecture.md`, plans 13 and 14.

**Legend (colours in the HTML view; shapes in both):**

| Colour | Meaning | Shape | Meaning |
|---|---|---|---|
| 🟩 green | built | `[( )]` cylinder | data store |
| 🟨 amber | being built now (plans 13, 14) | `([ ])` stadium | running process or service |
| 🟦 blue | planned (stages 3–6) | `{{ }}` hexagon | LLM / model |
| 🟥 red | security boundary (code, never a setting) | `[/ /]` parallelogram | input from you or the machine |
| 🟪 purple | the user | `{ }` diamond | decision / router |

---

## 1. End state: the whole system

```mermaid
flowchart TB
  classDef built fill:#14532d,stroke:#4ade80,color:#f0fdf4
  classDef now fill:#713f12,stroke:#facc15,color:#fefce8
  classDef plan fill:#1e3a8a,stroke:#60a5fa,color:#eff6ff
  classDef guard fill:#7f1d1d,stroke:#f87171,color:#fef2f2
  classDef user fill:#581c87,stroke:#c084fc,color:#faf5ff

  YOU[/"You: keys, mouse, CLI, Lazy, chat"/]:::user

  subgraph HOSTS["Hosts"]
    MAC[/"This Mac: darwin tools, Swift helpers"/]:::built
    LIN[/"Any OS: psutil adapter"/]:::plan
    REM[/"Remote host over SSH: lucy_probe"/]:::plan
  end

  subgraph PLANE["Collection plane"]
    ADP[["Platform adapters per job"]]:::plan
    COL(["Collector login service"]):::built
    BUS(["Event bus: outbox + bus.sock"]):::now
    SUMB(["Summary builder"]):::now
    RUN(["Task runner"]):::plan
  end

  subgraph STORE["state.sqlite3 + knowledge/"]
    ST[("State: latest, history, changes, metrics")]:::now
    ACT[("Activity: journal, episodes")]:::now
    EXP[("Experience: memories, recipes, vectors, FTS")]:::plan
    STD[("Standing: prompts, context docs, summary")]:::now
  end

  subgraph AI["LLM layer"]
    GW{{"lucy_llm gateway: profiles"}}:::now
    PROV{{"claude, codex, gemini, ollama, openai-compatible"}}:::plan
  end

  subgraph ROLES["Roles"]
    LUCY(["Lucy operator F4"]):::built
    LCC(["Lucy · Control"]):::now
    LAZY(["Lazy, stateless"]):::built
    TASK(["Task sessions"]):::plan
    NAT(["Plain Claude Code, read-only"]):::now
  end

  subgraph UI["Windows"]
    HOME["Home: Dashboard, Connections, Rail, Logs"]:::built
    CTRL["Lucy Control: master control"]:::now
  end

  GUARD["Guards: CHECKS, ALLOWED, confirm guard, masking"]:::guard

  MAC --> ADP
  LIN --> ADP
  REM --> ADP
  ADP --> COL
  COL --> ST
  ST --> BUS
  BUS --> SUMB
  SUMB --> STD
  BUS --> RUN
  RUN --> TASK
  ST --> HOME
  STD --> LUCY
  STD --> LAZY
  STD --> NAT
  EXP --> LAZY
  EXP --> LUCY
  LUCY --> GW
  LAZY --> GW
  TASK --> GW
  LCC --> GW
  GW --> PROV
  HOME --> ACT
  LAZY --> ACT
  LUCY --> ACT
  ACT --> RUN
  RUN --> EXP
  YOU --> HOME
  YOU --> CTRL
  YOU --> LAZY
  YOU --> LUCY
  CTRL --> STD
  CTRL --> EXP
  GUARD -.- LAZY
  GUARD -.- LUCY
  GUARD -.- ST
```

**In one sentence:** one collector per host writes everything the machine is doing into one store; a summary, history, a journal of what you and the AIs did, and a library of learned experience all live beside it; every view and every model reads from it; every AI change goes through a gateway, the guards, and your approval.

---

## 2. Today vs end state

```mermaid
flowchart LR
  classDef built fill:#14532d,stroke:#4ade80,color:#f0fdf4
  classDef now fill:#713f12,stroke:#facc15,color:#fefce8
  classDef plan fill:#1e3a8a,stroke:#60a5fa,color:#eff6ff

  subgraph TODAY["Today"]
    T1["One collector, store of latest readings"]:::built
    T2["Home + Lucy Control F8"]:::built
    T3["Lucy Claude with MCP tools"]:::built
    T4["Lazy with Machine.md"]:::built
    T5["Settings + prompt overrides, versions"]:::built
  end

  subgraph NOW["Being built"]
    N1["History, changes, metrics"]:::now
    N2["State summary, brief, summary, changes"]:::now
    N3["Lazy reads the summary"]:::now
    N4["leaf in-pane, Markdown prompts"]:::now
    N5["Lucy · Control + Meta Prompter, drafts"]:::now
    N6["Connections, explorer on the store"]:::now
  end

  subgraph END["End state"]
    E1["Journal: one timeline of everything"]:::plan
    E2["LLM gateway, any provider"]:::plan
    E3["Memories that fade and strengthen"]:::plan
    E4["Shortcuts with no model call"]:::plan
    E5["Self-tuning summary and prompts"]:::plan
    E6["Any OS, remote hosts"]:::plan
  end

  T1 --> N1 --> E1
  T1 --> N2 --> E5
  T4 --> N3 --> E4
  T5 --> N4 --> E5
  T3 --> N5 --> E2
  T2 --> N6 --> E6
  E1 --> E3 --> E4
```

| Capability | Today | Plans 13–14 | End state |
|---|---|---|---|
| Machine state | Latest readings, one collector | + history, changes, per-minute metrics | + any OS, remote hosts |
| Orientation for AI | Machine.md excerpts (910 KB) | Summary core ~1.5K tokens + sections; `brief()` | Self-tuned summary; context packages per role |
| What happened | Control edits only | Control + Claude Code reads; plan 19: one journal (dashboard, Lazy, Lucy, collector) | One journal: dashboard, Lazy, Lucy, tasks |
| Experience | Runbook, Lazy guidance | Unchanged | Memories, recipes, retrieval, shortcuts |
| Models | Claude only, called ad hoc | Plan 19: every stateless call through the gateway (profiles, `claude` adapter, `llm_calls`) | Gateway with profiles; any provider |
| Control | Settings, Services, Context & Prompts | + leaf in-pane, Lucy · Control, Meta Prompter | + AI wiring, Data & knowledge, tasks, meta-prompt schedules |

---

## 3. End state: Lucy Control (the master control window)

```mermaid
flowchart TB
  classDef built fill:#14532d,stroke:#4ade80,color:#f0fdf4
  classDef now fill:#713f12,stroke:#facc15,color:#fefce8
  classDef plan fill:#1e3a8a,stroke:#60a5fa,color:#eff6ff
  classDef guard fill:#7f1d1d,stroke:#f87171,color:#fef2f2

  F8(["F8 Lucy Control"]):::built
  F8 --> SET["Settings: every setting, schema-checked"]:::built
  F8 --> SVC["Services & Tasks: collector, store, access, task queue"]:::now
  F8 --> CTX["Context & Prompts: layers, diff, versions, summary spec"]:::now
  F8 --> MP["Meta Prompter: ask, review diff, apply"]:::now
  F8 --> LCC(["Lucy · Control: drafts changes"]):::now
  F8 --> AIW["AI wiring: roles, providers, fallbacks, usage"]:::plan
  F8 --> DK["Data & knowledge: memories, recipes, retention"]:::plan

  SET --> LEAF[/"Opens in leaf inside the pane"/]:::now
  CTX --> LEAF
  MP --> LEAF
  LCC -- "propose" --> DRAFT[("drafts")]:::now
  DRAFT --> MP
  MP -- "apply after confirm" --> SAVE["Validated, versioned, undoable save"]:::built
  SAVE --> DEN["DENIED keys and code: never editable"]:::guard
```

Rule: anything LucyTop manages has a manage surface here; LLM changes are drafts you apply; your edits always win over automatic tuning.

---

## 4. End state: how one request is handled

```mermaid
flowchart TB
  classDef built fill:#14532d,stroke:#4ade80,color:#f0fdf4
  classDef now fill:#713f12,stroke:#facc15,color:#fefce8
  classDef plan fill:#1e3a8a,stroke:#60a5fa,color:#eff6ff
  classDef guard fill:#7f1d1d,stroke:#f87171,color:#fef2f2
  classDef user fill:#581c87,stroke:#c084fc,color:#faf5ff

  Q[/"You ask or type a line"/]:::user
  Q --> T0{"Tier 0: fixed rules"}:::built
  T0 -- "a command" --> RUNN(["Run natively"]):::built
  T0 -- "a request" --> T1{"Tier 1: learned shortcut?"}:::plan
  T1 -- "established memory or recipe" --> DRAFTC["Draft the known command"]:::plan
  T1 -- "no match" --> PKG["Context package: summary core, memories, recipes, journal slice"]:::now
  PKG --> T2{{"Tier 2: model via gateway"}}:::now
  T2 --> PLAN["PLAN, CHECK, FINDING"]:::built
  PLAN --> CHK["CHECK allowlist only"]:::guard
  PLAN --> ANS["NOTE, COMMAND or ASK"]:::built
  DRAFTC --> APPROVE{"You approve with Enter"}:::user
  ANS --> APPROVE
  APPROVE --> EXEC(["Command runs"]):::built
  EXEC --> J[("Journal entry")]:::now
  J --> EP["Episode ends"]:::now
  EP --> MEM["Memory proposed, effect checked against changes"]:::plan
  MEM --> STR{"Repeated and confirmed?"}:::plan
  STR -- "yes" --> SC["Becomes a tier 1 shortcut"]:::plan
  SC -.-> T1
```

Today the path is tier 0 then the model with Machine.md; tier 1 and the learning tail arrive in stages 3–5.

---

## 5. Data lifecycle

```mermaid
flowchart LR
  classDef built fill:#14532d,stroke:#4ade80,color:#f0fdf4
  classDef now fill:#713f12,stroke:#facc15,color:#fefce8
  classDef plan fill:#1e3a8a,stroke:#60a5fa,color:#eff6ff
  classDef guard fill:#7f1d1d,stroke:#f87171,color:#fef2f2

  JOB(["Job runs"]):::built --> MASK["Mask secrets"]:::guard
  MASK --> LAT[("latest")]:::built
  LAT --> KIND{"state or metric?"}:::now
  KIND -- "state" --> HIS[("history + changes")]:::now
  KIND -- "metric" --> MET[("per-minute rollup")]:::now
  HIS --> EVT(["state.changed event"]):::now
  EVT --> SUM["Rebuild summary"]:::now
  SUM --> DOC[("core + sections")]:::now
  DOC --> READ["brief, Lazy, Claude Code"]:::now
  HIS --> RET["Retention prune"]:::now
  MET --> RET
```

---

## 6. End state: models are plug-in

```mermaid
flowchart TB
  classDef built fill:#14532d,stroke:#4ade80,color:#f0fdf4
  classDef now fill:#713f12,stroke:#facc15,color:#fefce8
  classDef plan fill:#1e3a8a,stroke:#60a5fa,color:#eff6ff

  subgraph R["Roles"]
    RL(["Lucy operator"]):::built
    RS(["Stateless: Lazy"]):::built
    RT(["Task"]):::plan
    RN(["Native assistant"]):::now
  end
  R --> GW{{"Gateway: profile picks provider, model, tools, budget"}}:::now
  GW --> C{{"claude"}}:::built
  GW --> X{{"codex"}}:::plan
  GW --> G{{"gemini"}}:::plan
  GW --> O{{"ollama, local"}}:::plan
  GW --> A{{"openai-compatible"}}:::plan
  GW --> LOG[("llm_calls: usage per provider")]:::now
```

---

## 7. End state: learning and self-tuning

```mermaid
flowchart LR
  classDef now fill:#713f12,stroke:#facc15,color:#fefce8
  classDef plan fill:#1e3a8a,stroke:#60a5fa,color:#eff6ff
  classDef guard fill:#7f1d1d,stroke:#f87171,color:#fef2f2

  USE["Usage: sections read, discovery commands"]:::plan --> TUNE{{"Tuner prompt, scheduled"}}:::plan
  TUNE --> PROP["Proposed spec, overlay or intent map"]:::plan
  PROP --> VAL{"Valid? budget, sources, no secrets"}:::guard
  VAL -- "no" --> DROP["Discarded"]:::plan
  VAL -- "yes" --> VER[("New version")]:::now
  VER --> MEAS{"Worse after 30 requests?"}:::plan
  MEAS -- "20 percent worse" --> RB["Roll back"]:::plan
  MEAS -- "no" --> KEEP["Keep"]:::plan
  FRZ["Your edits and frozen layers"]:::guard -.-> TUNE
```

---

## 8. Roadmap

```mermaid
flowchart TB
  classDef built fill:#14532d,stroke:#4ade80,color:#f0fdf4
  classDef now fill:#713f12,stroke:#facc15,color:#fefce8
  classDef plan fill:#1e3a8a,stroke:#60a5fa,color:#eff6ff

  S0(["0 Baseline"]):::built --> S1(["1 Collection plane"]):::built
  S1 --> P14(["Plan 14: Control, leaf, Meta Prompter"]):::now
  S1 --> S2(["2 Summary and history"]):::now
  P14 --> S2
  S2 --> S3(["3.1 Journal, gateway, bus (plan 19)"]):::now
  S3 --> S3B(["3.2 Tasks, Decisions, F12, providers, AI view (plan 20)"]):::plan
  S3B --> S4(["4 Knowledge library"]):::plan
  S4 --> S5(["5 Learning loops"]):::plan
  S5 --> S6(["6 Any computer, remotes"]):::plan
```

---

## 9. Questions to confirm direction — answered Dec 13 (see `23_Direction_Decisions.md`)

1. **Single store, single collector per host; remotes over SSH, nothing installed:** confirmed.
2. **Drafts or auto-apply:** drafts only, forever; the owner approves every change.
3. **What else Lucy Control manages:** local models and GPU (generic model-server control), every background process, Decisions, plans and live views; Lucy Control is the master control plane.
4. **Providers:** interchangeable, as backup or chosen, with no loss of capability; claude default; ollama and openai-compatible in plan 20; codex, gemini and opencode later as plugins.
5. **Learned shortcuts with no model call:** confirmed as a hard goal.
