# 30 · TODO: School: how LucyTop learns to get better

*Dec 13 2026. A to-do list for a later design, not a design. Owner: "make a TODO for school ... just like people learn this will learn through experiencing and learning and reading and doing tasks so it gets better and better and through observation of a user doing things". Builds on design 26 (knowledge library, memories, dreaming, state of mind, guarded self-modification) and Stage 5 (learning loops) in 08/16.*

## The idea

LucyTop learns the way people do, through four channels, and gets measurably better over time:

| Channel | How a person learns | How LucyTop would |
|---|---|---|
| **Reading** | manuals, docs, books | the baseline indexers (Stage 4a), then *studying*: working through a manual and writing what it learned as memories |
| **Experiencing** | living through events | the collector, journal and episodes → soft memories (Stage 4a) |
| **Doing** | practice, homework, tasks | carrying out tasks, recording outcomes, and practising in a safe sandbox |
| **Observing** | watching an expert | watching the owner work (shell, apps, Lazy, edits) and learning their ways |

## To do

### Curriculum and reading
- [ ] A **curriculum**: what LucyTop should know about this machine, ranked by what the owner actually uses (usage scores, apps, toolchains), as a living list in the Knowledge section.
- [ ] **Study sessions** while dreaming: pick a topic from the curriculum, read its manuals and docs, and write *study notes* (soft memories, form `relation`/`index`) that answer "how do I … with this?". Budgeted model calls.
- [ ] Learn new apps and tools as they appear (installed app → added to the curriculum).

### Doing and practice
- [ ] **Homework:** after a task, a short self-review in the voice's focus monologue (what worked, what didn't) → memory.
- [ ] **Practice in a sandbox:** rehearse read-only commands, or commands in a scratch container or VM, to learn their output before using them for real. Never on the live machine without a Decision.
- [ ] **Hypotheses as experiments:** relations marked `hypothesis` get a test plan; tests that only read run as practice, anything else becomes a Decision (Stage 4b hypothesis testing).

### Observing the owner
- [ ] **Watch with consent:** what the owner runs in Lazy and the shell, which apps and files they use, how they fix things. Learn their **habits and preferences** (soft memories, form `relation`), never their secrets (masking, never-read list).
- [ ] **Apprenticeship moments:** when the owner does something LucyTop didn't know, ask once "want me to remember how you did that?" (the existing ask path).
- [ ] An owner switch and a clear view of what was learned by observation (Knowledge section), with forget.

### Exams and grades: getting better and better
- [ ] **Exams:** a probe set per subject (questions with known good answers, built from manuals and past episodes); run while dreaming; grades recorded over time (shared with self-modification's held-out probes, design 26 §4.14).
- [ ] **Report card** in Lucy Control: subjects, grades and trend, what was studied, what was learned by observation, where it is weak.
- [ ] **Learning goals:** weak subjects move up the curriculum.
- [ ] Measures: discovery steps per request going down, first-try success going up, owner corrections going down.

### Guardrails
- [ ] Everything learned is a record; changing behaviour (shortcuts, routes) stays a Decision (Stage 5), and prompt changes stay within design 26 §4.14's box.
- [ ] Budgets for study and exams; F12 pauses school.
- [ ] No overfitting: exams span the whole history, not this week's tasks.
- [ ] Privacy: observation never captures secrets, and the owner can see and forget anything.

## When

After Stage 4a (plan 29) and with Stage 4b. The design brings together Stage 5 (learning loops) from 08/16, design 26 §4.14 and this list.
