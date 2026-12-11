# LucyTop brainstorm and decision log

**Started:** December 11, 2026 · **Status:** living document, updated every session.
**Builds on:** [01 Current state](01_LucyTop_Current_State.md) · [02 Paths](02_Paths_to_End_State.md) · [03 Open questions](03_Open_Questions_for_TRD.md) · [04 Discussion guide](04_Brainstorm_Discussion_Guide.md) · [PRD](Universal_Meta_Controller_PRD.md)

How this file works:
- **Where we are:** what's true in the code now. Refresh it when that changes.
- **Decisions:** only what the owner has decided, each with its reason.
- **Open questions:** in priority order. Strike them through when they're decided.
- **Ideas:** go wide here. Mark the promising ones ★ and the ones to drop ✗.
- **Parking lot:** good ideas that are out of scope for now.

---

## 1. Where we are (main at `d115621`)

| Area | State |
|---|---|
| Layout | F2 dashboard · F3 Connections · F4 Lucy Claude · F5 Lazy Terminal (banner + feed) · F6 rail · F7 System Logs |
| Config | All settings and prompts live in `config/`: `lucytop.yaml`, `data/*.yaml`, `prompts/*.yaml`, `lucy_runbook.md`. Security boundaries stay in code. |
| Lucy Claude (F4) | Executive officer to the user as commander. Resumes its conversation across restarts. MCP tools let it look (snapshot, report, inspect, read panes) and operate the dashboard by keyboard and click. It can also delegate to Lazy and keep its operating book. |
| Approval today | Moving around the dashboard needs no approval. These ask the user every time: answering a y/n (stop or kill a process, Wi-Fi, VPN, Tailscale), handing work to Lazy, running tests. Quit is never allowed. |
| Lazy Terminal (F5) | A real zsh. Lines are routed locally: run, ask, write a command, or unsure. Lazy drafts commands and the user runs them with Enter. Context survives timeouts and restarts. Also available standalone as `lazy`. |
| Recipes | Two seeds. Lazy's `optimize` clusters past requests into reviewable guidance; Lucy Claude's operating book holds tool recipes it adds to as it learns. |
| Not built (PRD core) | A recorded action → approval → dispatch → event loop owned by LucyTop. Commands still run in the user's shell or in Claude's own Bash. Nothing is replayable or governed end to end. |

### Since the Dec 10 docs
- Doc 02's Phase 0 "merge the YAML branch" is done.
- Doc 03 A5 (whether dashboard tools are pre-allowed) is answered in practice. Navigation is pre-allowed, and any machine change goes through a confirmation the user approves. **Needs recording as a decision.**
- Doc 03 A4 is partly answered: one LucyTop-aware agent (Lucy Claude) replaces the two Claude panes.
- Doc 03 C4 has started: the operating book is a first recipe store.

---

## 2. The central tension

Doc 02 recommended **evolving in place around a "governed command" spine**: LucyTop records each proposed action, the user approves the exact argv, and LucyTop launches and logs it. It rejected **"agent-host first"** (the Claude conversation as the runtime).

Recent direction (Lucy Claude as the executive officer acting for LucyTop) leans toward agent-host. These can be combined: Lucy Claude proposes and a LucyTop-owned spine approves and runs. But the order and emphasis are an open decision. See Q1.

---

## 3. Decisions

| # | Decision | Why | Date | Revisit when |
|---|---|---|---|---|
| D1 | Evolve LucyTop in place; no rewrite or new repo | Protects working views and tests (doc 02) | 2026-12-10 | A benchmark shows the stack misses targets |
| D2 | All behaviour-affecting settings and prompts live in `config/`; security boundaries stay in code | Owner wants LucyTop's behaviour modifiable through files | 2026-12-11 | — |
| D3 | F3 = Connections, F4 = Lucy Claude (LucyTop-aware), no plain Claude pane | Owner decision | 2026-12-11 | — |
| D4 | Lucy Claude is the executive officer; the user is the commander. It operates existing panes and tools and does not redesign LucyTop unless ordered. | Owner decision | 2026-12-11 | — |
| D5 | Lucy Claude navigates and clicks without approval; machine changes, delegation to Lazy and tests need approval; quit is never available | Owner asked for keyboard/click control; the confirmation guard keeps machine changes with the user | 2026-12-11 | The governed spine exists (then machine changes route through it) |
| D6 | Operating book (`config/lucy_runbook.md`) is checked first and extended as Lucy Claude learns | Minimize work and tokens per action | 2026-12-11 | — |

---

## 4. Open questions (priority order)

1. **Q1. What is the core of the product: Lucy Claude acting for you, or a LucyTop-owned governed execution loop that any agent proposes into?** This decides the next build (doc 02 Phase 1 versus deepening Lucy Claude). *First, the owner describes a real moment from the past week they wish LucyTop had handled, and how far it should go alone.*
2. **Q2. The first end-to-end task.** Which concrete job must work completely first, for example "free port 5432" or "why is the fan loud"? (03 C1)
3. **Q3. Does Lazy Terminal stay a separate agent,** or become the commander's governed shell that Lucy Claude drives? (04 provocation)
4. **Q4. Provider:** Claude first behind a thin adapter, with Codex later? Check the subscription terms for automated use. (03 A2)
5. **Q5. Linux:** real need or PRD default? (03 A3)
6. **Q6. Storage authority:** SQLite canonical for runtime, files for human-authored docs and recipes? (03 B2)
7. **Q7. Should recipes merge?** Lazy `optimize` guidance and Lucy Claude's operating book are two stores today. (03 C4)
8. **Q8. Performance baseline:** the 5-minute footprint measurement (doc 02 Phase 0, PRD M0) is still not done. (03 B5)
9. **Q9. Personal tool or team tool?** This changes install, config and docs. (03 C7)

---

## 5. Ideas

| Idea | ★/✗ | Notes |
|---|---|---|
| Lucy Claude proposes into a queue; LucyTop's spine approves and runs | | Combines doc 02 Phase 2 with D4 |
| "What changed since yesterday?" diff of services, listeners and apps | | From doc 04 Theme 1 |
| Recipes Lucy Claude saved and that have been validated replay without the model | | PRD M4; the operating book is the seed |
| Status line: "2 pending · 1 running · Lucy idle" | | Doc 04 Theme 5 |
| | | |

---

## 6. Parking lot

- Remote hosts over SSH; GUI app control; voice (PRD P2/P3).
- Textual or prompt_toolkit for a plan editor (03 B3). Only if curses proves inadequate.
- Zoom alignment and the Network view's stray comma (C12 from doc 06).

---

## 7. Session notes

### 2026-12-11: session 1
- Reviewed docs 01–06 and the PRD against the code as it is now.
- Recorded what has changed since Dec 10, and decisions D2–D6 made in practice during the build.
- Raised the central tension (§2). Next: Q1, starting from a real moment in the owner's week.
