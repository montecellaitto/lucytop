# 25 · Consistency check: every reference doc against the vision

Status: report · Dec 13 2026 · **Section E decided (see 23). Section B applied Dec 13** to 01, 02, 05, 06, 07, 08, 10, 11, 12, 15, 16 (md + html), 17, 18, 19, 21, 22 and 23 (changed lines marked **(23)**), except B11 (CLAUDE.md: for the coding session at the Stage 2 merge). Sections C and D go into the revision of design 24 and the carry-over of docs to `docs/design/`.
Yardstick: the PRD (`Universal_Meta_Controller_PRD.md`) plus the owner's decisions in `23_Direction_Decisions.md` ("a master control plane, one place where I can do everything"; swappable LLMs with no loss of capability; every background process visible and manageable in Lucy Control; drafts only; keep it simple; nothing is fixed because it exists).
Method: three read-only reviews in parallel (PRD + 01–07; 08/10/11/12/15/16/17/18 + CLAUDE.md; plans 09/13/14/19/21/22/24), merged here.

## A. The big gap: the PRD's governed-action spine disappeared

The PRD's P0 core is **one lifecycle for every consequential action** (EXE-01..07): proposed → approved → running → done / failed / unknown, each approval bound to the exact action and expiring, plus a **global pause and emergency stop** that needs no model and works from any pane (§4.4, §7, NFR-05). Docs 01–02 called this the critical gap ("governed command spine", milestone M1) and 07 Q1 deferred it ("revisit when the spine exists"). From 08 on, the word "broker" never appears again; 07 Q1 was never closed.

What exists instead is **seven separate approval paths**, each built on its own:

| Path | Where |
|---|---|
| Lazy's Enter on a drafted command | Lazy |
| `dashboard_confirm` y/n | Lucy MCP |
| `propose()` drafts, `a`/`x` in the Meta Prompter | plan 14 |
| Always-ask MCP tools (Claude Code's own prompt) | Lucy |
| Tool elevations, `approvals` table | design 24 |
| Heavy model-server actions y/n | 23 |
| `lazy optimize apply` and its `pending` table | Lazy CLI |

And no global stop: only per-service on/off.

**Proposed reconciliation (owner decision, section E):** one **actions** record and lifecycle, seeded by design 24 (rename its `approvals` table to `actions`): every path above writes an action row (drafts stay files but get a row), keyed by an args hash, re-checked just before it runs, expiring, journaled by id. Lucy Control's **Inbox** is its view; **Running** shows what's in flight with pause / cancel / terminate kept distinct (EXE-07). A **global pause** (`tasks.paused` plus every dispatcher checks it) is reachable from a tmux key that works in any pane, from Control and from Lucy (always-ask). This closes 07 Q1.

## B. Contradictions with the owner's decisions (text fixes; Claude will make them once approved)

| # | Where | Says | Should say (per 23) |
|---|---|---|---|
| B1 | 08 §5.13 (auto-apply switch, "freeze from auto-tuning"), 08 §8 call 12, 10 §6.6, 11 §3, 17 (tuner, stage 5), 18 (learn step) | Tuning applies or rolls back by itself | Tuning writes a draft; a measured regression produces a rollback draft. 11 §3: tuning code may write **drafts** only |
| B2 | 08 §5.9, 10 §4 | Task runner inside the collector | Its own process, `--collector run --scope tasks`; the collector never calls an LLM |
| B3 | 08 §5.12, 10 §1/§5, 15 §10, 16 §1/§6, 17, 18 | Old provider/role tables; no opencode; gemini/ollama not operators; no Lucy·Control role | Every role swappable; opencode = operator on local models; HTTP for local background calls; the no-tools canary; 11 §4 scratch PATH also excludes opencode and ollama |
| B4 | 08 §5.13, 12, 15 §2, 16 §2–3, 17, 18, CLAUDE.md F8 row; 10 §1 omits Control entirely | Control = Settings, Services, Context & Prompts, Meta Prompter, AI wiring, Data & knowledge | Add model servers & GPU, the task runner, the Inbox, rollback drafts, bus and transcript readers; add Control to 10 §1–2; mark pane lists provisional pending the rebuild (E3) |
| B5 | 12 Future, 10 §3, 08 §5.5, 16 §4 | Memories proposed/approved; established memories become shortcuts automatically | Memory = record, kept automatically only when semantically novel; becoming a shortcut is a draft |
| B6 | 12 (Lucy Claude (Control)), 08 §5.13 | "Lucy changes nothing itself" | Settings, prompts and specs are drafts; actions follow the light/heavy rule; one function per action shared by both doors |
| B7 | 10 §6, 11 §3 | Security lists without the new ones | Add the tool catalog, the canary, CLI permission mapping, elevation; note the owner's approval to widen `ALLOWED` (23) |
| B8 | 08 §6, 10 §8, 15 §10, 16 §8, 17; 19's "split" paragraph, assumption 4, Task 9 reason text | Stage 3 is one (or two) plans; plan 20 brings the Lucy provider switch | Stage 3 = plan 19, plan 20 (design 24), model servers & GPU, then Lucy panes on other CLIs |
| B9 | 12 ("stateless call = sandboxed `claude -p`"), 15 §2, 17, 18 ("System Logs", "Dashboard (Home)") | Provider-specific term; old names | "No tools, no session, any provider"; Logs, Dashboard; add terms: task runner, profile, provider, tool catalog, elevation, model server, action, Inbox |
| B10 | 16 §9, 15/16 status marks, 08 header ("draft") vs 10 ("approved") | Open questions and stale status | Point 16 §9 to 23's answers; refresh marks; regenerate 16.html |
| B11 | CLAUDE.md conventions | Read 10 and 11 before building | Add: "23_Direction_Decisions.md overrides 08, 10 and 16 where they conflict" (CLAUDE.md edit is the coding session's, at merge) |
| B12 | 23 §9.2 override list | Misses 08 §5.5, §5.13, 10 §6.6 | Add them |

## C. Problems inside the new design 24 (Claude will fix; listed so the owner can object)

| # | Problem | Fix |
|---|---|---|
| C1 | A `command` elevation "runs with the user's shell" in the runner, against 10 §2 ("the runner never uses a shell") and PRD EXE-02 | The runner never runs a command. Approving one hands a drafted command to Lazy (Enter, as today) with its argv, cwd and host recorded (RUN-01); the run continues with "handed to the owner" |
| C2 | Optimizer writes its own `pending` table though §4.6 says "no third destination" | Optimizer output becomes an action row in the Inbox; its existing apply flow is that action's apply |
| C3 | Fallbacks could silently reach a metered, API-key provider (PRD LLM-01) | Rule: a fallback never moves to a metered or keyed provider unless the profile names it explicitly |
| C4 | Three provider registries (22's `llm_providers.yaml`, 24's `llm.servers`, the model-server adapters) | One registry: `llm_providers.yaml` seeds discovery for all three |
| C5 | A second LaunchAgent for the task runner; 22's install knows one label | Install, upgrade and uninstall handle every scope's label (or the task runner rides the collector's lifecycle, see E) |
| C6 | Key collisions: `p` (prune/provider/preview), `t` (test/bench), `a` (apply/"always allow" — widens a grant) | One key table in 12 (the reviewer's grammar); "always allow" gets its own key |
| C7 | Header says 16 §9.1 "taken as confirmed" while 23 still lists it open | Ask the owner (E8) |
| C8 | Lucy's own native tools (Bash, Edit) in the operator role are never stated; drafts-only is hollow if Lucy can edit files by shell | State the operator policy (E5) |

## D. Plans: wasted work and drift

| # | Finding | Fix |
|---|---|---|
| D1 | **Two copies of the docs.** Stage 2 committed the docs to `docs/design/` (01–22); 23, 24 and this report exist only untracked in `development_docs/` on main. The two copies of plan 19 already differ | At the Stage 2 merge, move 23–25 into `docs/design/`; then this partner writes only there (coding session's call on timing) |
| D2 | 21 says "nothing has moved", 22 "nothing built": both are built on `feature/stage2-summary` (unmerged); 21's `layout/` package wasn't built (layout lives in `cli.py`) | Mark both "built on stage 2, unmerged"; fix 21's tree; add `llm/` to it |
| D3 | 19 Tasks 8–9 build a split AI Wiring pane, `@lucy_ctl_ai`, `ui.control.ai_share`, heal logic and tests, all thrown away if Control becomes one pane | Keep their data and row functions as section renderers; mark the pane/layout steps blocked on E3 |
| D4 | 19 Task 4 reworks the Logs pane's model child and the optimizer, then 24 replaces both with tasks | Task 4 wraps only the call sites |
| D5 | 19 profiles `needs: []`, 24 locks `needs: [notools]` | Give 19's `ClaudeCLI` the `notools` cap now |
| D6 | 19 Tasks 6 and 9 hard-code two Lucy roles (C/CC) | One `lucy` role with the pane as a ref, so either E4 outcome works |
| D7 | 24 says the restructure is "in progress" | It is done on the Stage 2 branch |

## E. Decisions for the owner (the ones this check raises)

1. **One action lifecycle** (section A) replacing the seven approval paths, with Lucy Control's Inbox as its view. Closes 07 Q1. *Recommended.*
2. **Global pause / emergency stop**: one key from any pane, no model needed. *Recommended.*
3. **Lucy Control as one pane with sections** (Inbox, Running, Activity, AI, Models·GPU, Context, Knowledge, Settings) and one key grammar. *Recommended.*
4. **One Lucy conversation** that follows the owner between Home and Control, instead of F4 and a separate CC. *Recommended.*
5. **Lucy's own shell and file tools in the operator role**: off (everything through LucyTop's tools and Lazy), or per-call approval as today. *Recommended: per-call approval as today, each becoming an action row in the Inbox.*
6. **Commands from background tasks** go to Lazy for Enter (C1), never run by the runner. *Recommended.*
7. **No hidden fallback to metered providers** (C3). *Recommended.*
8. **16 §9.1** one store and one collector per host, remotes over SSH with nothing installed; **16 §9.5** approved shortcuts never call a model (hard goal). Still unconfirmed.
9. **Recorded deviations from the PRD:** Linux collectors deferred to stage 6 (PRD SYS-01..03 are P0); the CPU target (PRD NFR-01, under 1%) waived until the optimisation pass (stage 1 measured 7.2%). Confirm both.

## F. PRD requirements with no home yet (after E1–E2 they mostly have one)

- EXE-01/03/04/05/06/07: planned/executing/executed views, editing pending actions, breakpoints, revision-bound approvals, user precedence, pause vs cancel vs rollback → E1/E2.
- RUN-01/03/05/07: a registry of owned processes (PID + start time), reconcile on restart → Running section on top of E1.
- §4.2/§7.1: visible coverage labels (managed / observed / unmanaged shell).
- §7 Audit with integrity checks (the journal has none).
- §4.4 Resources: LucyTop's own CPU/RAM and store size in Control → Running header.
- KNO-03: an inferred preference never grants authority (applies to 08 §5.10's interaction profile).
- MEM-02: absent / unknown / stale / permission-denied / unsupported shown distinctly (08 covers age only).
- NFR-11 / LEARN-04: zero-model replay → E8 (§9.5).

## G. Fine as they are (superseded explicitly)

10 §4 runner placement (by 23/24); 08 §5.6/§5.10/stage 5 auto-apply (by 23 §9.2); 07's "look exactly like the old LucyTop" (by 23); 07 §2a memories (by 23); 01/05/06 status text (historical; mark them so); 02's ADR folder (23 is the decision log); 16.html matches 16.md word for word.

## H. Home window review (UI/UX, Dec 13; feeds decision E3)

**Today:** 8 tmux panes. Rail full height; Logs a column beside it; center = Dashboard (55%) over Connections + Lucy Claude; right ≈36% = Lazy header, Lazy, Activity Feed.

**Problems, worst first:**
1. A wall of everything: Logs (3 live panels), feed and banner are always on, while what the owner works *in* is squeezed: Lucy gets about a quarter of the screen; Lazy (the native shell, PRD primary) what's left after banner and feed.
2. Rail and Dashboard are one viewer split in two panes (keys 1–7 cross the seam; `@lucy_busy` forwarding and breakpoints exist only for that).
3. Duplicates: Dashboard `N`/`L`/`M`/`D` views vs the Connections and Logs panes.
4. Keys differ: pause `P` vs Space; refresh `R`/`r`/`f`; `e` = exited / expand / edit; `?` = help; per-row letters `t k w v u` in Connections. Dashboard "pause" will clash with a global pause.
5. Companion panes (header, feed) drift; `rejoin_companions` exists to repair them.
6. No narrow mode: at 100×30, eight slivers.
7. Home never says that something needs the owner (no Inbox count, pause state, Lucy busy).

**Proposed Home:** one *stage* for views, the shell under it, Lucy on the right; same Lucy column and status line as Control.

```
┌ LucyTop · local │ Inbox 3 (F8) │ tasks ▶ 2 │ Lucy idle │ ⏸ F12 ───────────────┐
│ Rail (nav)       │ STAGE: selected view                │ Lucy (one conversation)│
│ 1 Compute  41%   │ Compute & processes … drill-down,   │                        │
│ 2 Docker   3 up  │ inspect, Enter → detail             │                        │
│ 3 Users          │                                     │                        │
│ 4 Network 12 lst │                                     │                        │
│ 5 Storage  71%   ├─────────────────────────────────────┤                        │
│ 6 Apps           │ Lazy Terminal (status in its border │                        │
│ 7 Connections ⚠1 │ title; feed → journal)              │                        │
│ 8 Logs   FAIL 2  │                                     │                        │
│ 9 Machine        │                                     │                        │
└ 1-9 view · Enter open · Esc back · / find · ? ask Lucy · Space hold · F1 help ──┘
```

- **Rail = navigation + one status line per item** (the PRD's compact summary); drill-down happens in the stage.
- **Stage:** Dashboard, Connections and Logs swap into it (`swap-pane`; idle ones wait in a hidden window, so internal keys `Home`, `T`, `Logs` stay valid and nothing restarts). F2/F3/F7 = "show in stage".
- **Lazy** full center width under the stage; banner → border title; Activity Feed retired (the journal has it).
- **Lucy:** one pane C moved between Home and Control with `join-pane` (one conversation, decision E4).
- **Status line (tmux, not a pane):** Inbox count, task runner, Lucy busy/idle, **global pause on `F12`** as a tmux root key (works in any pane, no curses, no model).
- **Narrow:** under ~140 columns Lucy becomes an overlay (F4 toggles); under ~100 the rail becomes a tab strip. Stage and shell are never removed. Markers are text, not colour only.
- **One key grammar for Home and Control:** Enter open, Esc/`q` back, `/` find, `?` ask Lucy, Space hold, `r` refresh, F1 help; row actions `s` stop / `S` force, `o` on/off, `c` copy, each with `⚠ y/n`; Docker exited filter → `x`; retire `t k w v u`, `N L M`; `D` → Control Running.
- **Moves to Control:** collector staleness/start, Lazy's model/settings, the diagnostic report, the Live summary task (Home shows its result only).
- **Home observes and operates the machine; Control operates LucyTop.** Anything awaiting approval appears on Home only as a count and a link to the Inbox: one place to decide.
