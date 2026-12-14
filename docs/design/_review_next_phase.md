# Review for the next phase: docs 23/24/25 (+ older-doc edits, plan 19 box) against merged main

Read-only review · Dec 13 2026 · base `main` @ e5afb63 (Stage 2 merged). Docs read from the working tree: 23 and 24 have
uncommitted edits (23 gained "Design 24 approved" and "Next phase approved"; 24's status line), and 19 has a new
"Merged-code facts" bullet. Plan 20 (`20_Plan_Stage3_Tasks_Providers_Context.md`) appeared untracked during the review. I only
skimmed it, to avoid flagging what it already fixes. Paths are repo-relative; code paths are under `src/lucytop/`.

## 1. Decisions in 23 against the code

Legend: **T** already true · **P** partly true (or groundwork only; what's missing follows) · **C** contradicts today's code.

| # | Decision | St | Evidence / what's missing |
|---|---|---|---|
| 1 | 9.1 One store, one collector per host; remotes over SSH, nothing installed | T | `plane/collector.py:45-52` (lock per scope, all/service share). SSH remotes are stage 6 (not built, as planned) |
| 2 | 9.2 Drafts only, forever | T | `propose()` → `lucy/drafts.py`; apply only via Meta Prompter `a` / `lucy_settings`; no tuner exists. `setting()` is always-ask (owner y/n) |
| 3 | Memories: a record; automatic if semantically novel, explicit "remember this"; promotion to shortcut = draft | P | Only the unused `memories`/`vectors` tables (`plane/store.py:34-36,45`); no `remember` tool, no embeddings |
| 4 | 9.4 Providers interchangeable (backup/chosen), claude default | C | Hard-wired `claude -p`: `lazy/terminal.py:535-548`, `lucy/log_summary.py:13,263-269`, `lazy/optimize.py:117-121`; config `lazy.models`, `claude.timeouts` (`config/lucytop.yaml:11,43`) |
| 5 | Lucy panes interchangeable (level 2); opencode for local-model operator | C | `lucy/panes.py:142-168` launches only the `claude` CLI |
| 6 | Background local-model calls over HTTP (ollama/openai-compatible) | P | Only read-only probes `core/install.py:590-626`; no adapter |
| 7 | Background CLIs locked down + no-tools canary | P | claude lockdown argv in code (`lazy/terminal.py:535-537`: `--tools ""`, `--strict-mcp-config`, no session); no canary |
| 8 | 9.3 Control manages local LLM models and GPU (generic model-server adapters) | P | GPU read-only job `jobs/metrics.py:190` (ioreg IOAccelerator); no server/model job, no Models·GPU surface |
| 9 | Lucy light model tools pre-allowed, heavy always-ask (ALLOWED widened) | P | The split mechanism exists (`lucy/panes.py:25-28` ALLOWED vs always-ask); no model tools |
| 10 | Both doors, one function per action (Control = MCP) | P | Shared for settings/drafts (`lucy/settings.py`, `lucy/drafts.py:85`); collector on/off, store prune/VACUUM, access, upgrade are Control-only |
| 11 | Task runner = its own process `--collector run --scope tasks` (now: **collector child**, 23 "Next phase") | P | Lifecycle parts exist (`plane/service.py:28` argv(scope), `collector.py:45` lock(scope)); `SCOPES` lacks `tasks` (`collector.py:30`) |
| 12 | Background CLIs get catalog tools only | P | No catalog. Background calls today have no tools at all (`--tools ""`) |
| 13 | One tool catalog in code (grades, roles) | P | Hand list `lucy/panes.py:25-28` plus `mcp.TOOLS`; no grades |
| 14 | Elevation: an ungranted tool becomes an owner Decision | P | Nothing yet (no tasks) |
| 15 | No loss of capability when swapping; refuse with a reason | P | No gateway; a missing `claude` only shows "unavailable" in Lazy/Logs |
| 16 | Every background process visible and manageable in Control | P | Services & Tasks rows: collector, Summary, Store, Access, Install (`ui/control.py:1527` load_rows). Missing: log-summary child, Lazy helper calls, Lucy panes' state, bus |
| 17 | Home = one grid of live tiles, Lazy under it, Lucy right, status line | C | `cli.py:767-851` builds 8 panes (Rail, Dashboard, Connections, Logs, Lazy + feed + header, C) |
| 18 | One Decisions list (action record + lifecycle, icons/risk/state) | P | The Meta Prompter lists drafts and recent decisions (`ui/control.py:307-314`); no `actions` table (`plane/store.py:20-46`); seven approval paths remain |
| 19 | F12 global pause (tmux root key, store flag, every dispatcher checks it) | P | F12 is unbound (F8 only, `cli.py:446`). The word "paused" is taken: `lucy_store.paused()` = store full (`plane/store.py:444`), dashboard hold `ui.keys.pause: " "` (`config/lucytop.yaml:105`). Plan 20 Task 2 renames the first |
| 20 | Lucy Control rebuilt as one view with 9 sections | C | 4 pane kinds `ui/control.py:34` TITLES, `CONTROL_CORE` `cli.py:545`, `--control-pane` choices `cli.py:1349` |
| 21 | One key grammar on Home and Control (table in config, collision-checked) | C | Per-pane letters (`ui.keys`, `config/lucytop.yaml:~95-110`); Control `p` = store pass, `v` = VACUUM, `b` = rebuild; Space = dashboard hold |
| 22 | One Lucy (F4) + Luke (F9) in a swappable right column; Luke replaces CC | C | CC is a separate conversation: `lucy/panes.py:77-91`, `panes.CC` (`config/lucytop.yaml:211`), `mcp.CONTROL_KEYS["CC"]` (`lucy/mcp.py:26`); F9 is free |
| 23 | Lucy's native tools ask per call, each recorded as a Decision; Luke holds none | P | Asking per call is true (`--allowedTools` lists only MCP tools, `lucy/panes.py:103`). Not recorded: `branding()` has no hooks (`lucy/panes.py:84-91`) |
| 24 | Task commands → `▶` Decision → Lazy prompt, owner's Enter | P | `lazy_request` (always-ask) already types into Lazy; no tasks or actions |
| 25 | No hidden fallback to metered/API-key providers | P | Holds by default (claude only, no fallbacks); no `billing` data, no check of `ANTHROPIC_API_KEY` |
| 26 | 9.5 Shortcuts with no model call (hard goal) | P | Lazy's local router (`lazy/route.py` decide) runs without a model; no memories/shortcuts |
| 27 | CPU target waived until the optimisation pass | T | A recorded deviation; nothing to build |
| 28 | Linux collectors needed; Linux = local use | P | systemd user unit (`plane/service.py`), XDG data dir (`core/config.py:318-323`), installer. Jobs are macOS-only (ioreg, launchctl, Swift, `CHECKS` `/sbin/ifconfig`…); "real Linux untested" |
| 29 | Build order (19 → 20 → Linux → rebuild → GPU → plugins) | T | Matches 23 "Next phase approved" (adds step 0: the baseline fix) |
| 30 | A real leaf pane in Control (`--watch`), `w` opens a new terminal | C | leaf runs inside the Control pane with curses suspended (`ui/control.py:1130` `_leaf`); no `ui.control.terminal`; `@lucy_ctl_leaf` does not exist (only settings/services/prompts/meta/claude) |
| 31 | Live views (generated Markdown + Mermaid under `<data>/views/`) | P | Nothing yet; leaf exists |
| 32 | Design 24 approved: new MCP tools + a PostToolUse recording hook | P | None of `tasks`/`decisions`/`providers`/`preview`/`task_run`/`task_cancel`/`approve`/`reject`/`pause` exist; no hooks |
| 33 | Local models (HTTP adapters) stay in plan 20; CLI agents later as plugins | P | See 6 |

**Tally: 4 already true · 22 partly true · 7 contradict the code** (4, 5, 17, 20, 21, 22, 30: all are planned rebuilds or provider work, none a regression).

## 2. What changed in the older docs (e0aabf2, marked (23))

- **01, 05, 06**: a "Historical (Dec 13)" banner pointing to 15 and 23.
- **02**: the decision log is 23 (no ADR folder); the governed-command spine returns as the action lifecycle behind Decisions.
- **07**: Q1 closed (one action lifecycle plus F12); Q4 and Q5 answered; "look exactly like the old LucyTop" superseded.
- **08**: a supersede banner. Memories are records kept when semantically novel; a shortcut promotion is a ★ Decision. The tuner and the spec, overlays and recipes produce drafts; a regression produces a rollback draft (30 requests, 20% worse). The task runner is its own process. An opencode operator row; every role is swappable, with the canary, plugins and the metered rule. A Control superseded-layout note; no auto-apply ever. Stage 3 = 19 + 20, then Linux, rebuild, GPU.
- **10**: a banner. New rows for Control (master plane), the Task runner (`--scope tasks`) and Luke (read-only, hands off via `plan.handoff`). Lucy's native tools ask per call. §6 gains rules 6 (tuning = drafts), 8 (tool catalog + canary + elevation), 9 (action record), 10 (F12 pause) and 11 (no implicit metered fallback). Stages 3a/3b/3c added.
- **11**: security lists add the tool catalog and grades, provider argv/lockdown, the canary and CLI permission mapping, elevation and the pause check. `ALLOWED` widening for the light model tools is approved. Tuning writes drafts only. The scratch PATH also excludes codex/gemini/opencode/ollama.
- **12**: status "updated for 23". Lucy = execution and control (F4); Luke = advice and planning (F9, replaces CC). The Meta Prompter folds into Decisions. leaf becomes an always-visible pane. A stateless call works on any provider. Pad = live views. Memory = record. New Q5: does "Lucy" clash with the Shiny app?
- **15–18, 21, 22** (new in this commit as carried files): 25 says B-fixes were applied there; no (23)-marked lines in the diff.
- **19 box** ("Updated Dec 13", plus the working-tree "Merged-code facts"): assumptions 1–5 answered. Task 3 adds the `notools` cap. Task 4 wraps call sites only. Tasks 6/9 use one `lucy` role plus `luke`. Tasks 8/9 keep their data/row functions as section renderers and drop the split-pane steps. Module renames go to `lucytop.llm.gateway` / `plane.journal` / `plane.bus`. The guard uses package paths. Shim removal belongs to 19. module_map plus surface.json for new modules. Hooks go into `branding()`'s `--settings`. Journal tables get evict_order/retention.

## 3. Plan 19 (updated) and design 24 against the merged code: stale or wrong assumptions

Items marked ✓wt are already fixed by the working-tree edits (19 box, plan 20) and are listed so nobody fixes them twice.

**Plan 19**
1. **Flat paths everywhere in the task bodies** (Files/Modify lines, tests `tests/test_lucy_*.py`). The box maps only the 3 new modules. Fix: add a full mapping line. `lucytop.py`→`cli.py` (argparse ~`cli.py:1349`); `lucy_store`→`plane/store.py`; `lucy_collector`→`plane/collector.py`; `lucy_plane`→`plane/readers.py`; `lucy_access`→`plane/access.py`; `lucy_settings`→`lucy/settings.py`; `lucy_mcp`→`lucy/mcp.py`; `lucy_panes`→`lucy/panes.py`; `lucy_control`→`ui/control.py`; `lucy_overview|explorer|connections|docker|services|network`→`ui/*` (connections is `jobs/connections.py` + the F3 pane in `ui/`); `lazy_terminal|baseline|catalog|optimize`→`lazy/*`; `lucy_log_summary`→`lucy/log_summary.py`. Tests go to `tests/{plane,llm,lazy,lucy,ui,layout}/` (`tests/layout/test_lucy_main.py`, not "or wherever").
2. **`development_docs/` references**: lines 3, 37, 437 (Task 9 edits 12) and 477 (Task 10). Fix: `docs/design/`. The box sentence "this box must be carried into that copy" is done; drop it.
3. **Base** (line 39): "feature/stage2-summary after its fix pass is merged" → `main` @ e5afb63.
4. **Task 1 `KINDS` misses `setting`**: `lucy_settings.journal()` defaults to kind `setting` (`lucy/settings.py:129-132`) and `plane/summary.py:352` writes kind `setting`, so `record_now(..., "setting")` would raise `ValueError`. Task 1 also misses two direct `INSERT INTO journal` writers: `plane/summary.py:352` and `lucy/mcp.py:706` (`_journal`). Fix: add `setting` to KINDS and list both files.
5. **Task 1 prune**: `prune` is `_retain(p, now)` + `_evict` over `TIERS` (`plane/store.py:389-399, 526-611`). Tables outside `TIERS` are never evicted, and today `journal`/`episodes`/`llm_calls` are not retained at all. `store.evict_order` names that are not `TIERS` keys are silently dropped (`store.py:575`), and `store.table_max_mb.*` covers only keys present in the base file (`core/config.py:62-70`). Fix: Task 1 adds `TIERS` entries (episodes: ended only), `_retain` deletes, the `gone` keys, base `table_max_mb` keys and `evict_order` names. ✓wt partly (the box names evict_order/retention, not `TIERS`).
6. **Task 3 schema wildcards**: `lucytop.yaml:llm.profiles.*.provider` (mid-path `*`) is not supported. `lucy_config.spec()` matches exact keys or one trailing `head+".*"`, and only for children in the base file (`core/config.py:53-70`). Fix: extend `spec()` to match fnmatch patterns per segment (and add a test), or list each profile's keys.
7. **Task 3 unlocks a locked key**: `claude.timeouts.{classify,optimize}` sit under `DENIED` `lucytop.yaml:claude.*` (`core/config.py:25`). Moving them into editable `llm.profiles.*.timeout` makes them owner-editable. Fix: say so as an owner call. `migrate()` should also cover any personal `claude.timeouts` override (there can be none today, so it is a no-op; state that).
8. **Structure fixtures not mentioned**: `tests/structure/security.json` freezes `ALLOWED`, `DENIED`, `tools`, `always_ask`, `native_tools` and `claude_args` = `lazy_terminal.claude_args("CLI","PROMPT")` (`tests/structure/structure_helpers.py:55-69`). Task 2 (`events` in ALLOWED and tools), Task 3 (DENIED), Task 4 (`claude_args` removed) and Task 6 all break `test_security_lists_unchanged`. Removing `claude_args` (surface of `lazy_terminal.py`) or `MCP_JSON` (surface of `lucy_panes.py`) breaks `test_public_surface_kept`. Fix: each task re-records the fixture (`tests/structure/record.py`) with the diff shown to the owner, and `security()` reads `ClaudeCLI().argv`. ✓wt for surface.json of new modules only.
9. **`entry.json` freezes `--help`**: `--journal`, `--bus`, `--pause` (plan 20) and any new `--scope` choice change it. Fix: re-record it in the task that adds the flag (hidden ones use `argparse.SUPPRESS` like `--control-pane`, `cli.py:1349`).
10. **Task 4 guard exemptions** (`lucy_panes.py, lucy_access.py, lucytop.py`) → `llm/`, `lucy/panes.py`, `plane/access.py`, `cli.py` (`cli.py:923` starts `claude` for `--workspace`), plus the root shims until they go. `tests/test_guards.py` already sits at the tests root. ✓wt (box: "uses package paths").
11. **Task 6** hooks only `UserPromptSubmit`/`Stop`, and `--journal-hook C|CC`. 23 approves a PostToolUse recording hook, and the box renames the roles to `lucy`/`luke`. Fix: `--journal-hook lucy|luke` (pane key as ref). ✓wt (PostToolUse goes to plan 20, same `--settings` key).
12. **Task 3 caps vocabulary** `{sessions, tools, mcp, json, stream, local}` lacks `notools` and `catalog` (24 §4.2). Fix: define the full vocabulary once in Task 3.
13. **Global constraints**: the scratch PATH must also exclude `opencode` and `ollama` (11 (23)); line 49 still lists only claude/codex/gemini.

**Design 24**
14. **Line 8 and §7.1**: "the coding session's branch copy of plan 19 places the gateway at `core/llm.py`… owner to confirm". Stale: 19's box already says `lucytop.llm.gateway`, and 23 approved §7. Fix: state it as settled.
15. **Line 6 base**: "Stage 2 is merged… docs move to `docs/design/`" is done (e5afb63). Fix: past tense.
16. **§4.1 module_map**: the map is keyed by **old flat names** (`tests/structure/module_map.yaml`). The guard requires every `src/` file to be a value (`tests/structure/test_structure.py:25-35`), and `surface.json` is keyed the same way. New modules need a pseudo-key, as in the `lucy_install.py` precedent (`module_map.yaml`, "new in Task 15"). Fix: say "a pseudo-key `lucy_<name>.py: src/lucytop/...`". ✓wt partly (plan 20 says module_map + surface).
17. **§4.5/§4.10 tables**: the store already has an unused `tasks` table (`plane/store.py:38-39`: id, name, state, created, started, ended, input, output, error) and `llm_calls` (`:40-41`). 24 invents `task_runs`. Fix: reuse `tasks` for runs (plan 20 Task 6 does: "closed runs in `tasks`") and change §4.10 to match. Open-actions protection belongs in `TIERS` (where-clause on closed states, like `versions` at `store.py:398`), not as a separate guard. ✓wt in plan 20 Task 1.
18. **§4.6 pause name**: `lucy_store.paused(db)` already means "store full" (`plane/store.py:444`, used by the collector and Control), and `ui.keys.pause: " "` is the dashboard hold. ✓wt (plan 20 Task 2 renames it to `is_full`). 24 §4.6 should say so.
19. **§4.7 "`alive()` already takes a scope"**: true, but its default `"all"` means **any** scope, and three callers use the default: `plane/readers.py:93`, `plane/service.py:271`, `core/install.py:642`. A `tasks` heartbeat would read as "collector alive" there. Fix: those callers pass `("all","service")` (as `cli.py:207,222` and `readers.py:177,189` already do), or `alive("all")` excludes `tasks`. **Open in plan 20** (not found there).
20. **§4.7 second login service** (`collector.tasks_label`, `LUCYTOP_TASKS_LABEL`, `install.json` list of services): superseded by "collector child" (23 Next phase; plan 20 line 15). As written it also assumed `service.label()` and `refusal()` take a label; they don't (`plane/service.py:21-25, 133-145`), and install records single `service`/`service_previous` dicts (`core/install.py:496-532, 803, 840-847`). Fix: rewrite §4.7 to the child design and drop the label/install bullets.
21. **§4.7 the child under the collector**: the `--scope` wait loop runs only for `scope == "service"` (`collector.py:368`), and a non-service collector leaves on idle (`collector.py:152-154`). The `tasks` scope must neither leave on idle nor spin on the lock. A collector that leaves for idleness must stop its child. Fix: state both rules (plan 20 Task 6 tests a supervisor; check it covers the leave path).
22. **§5 test sandbox**: "failing `curl`/`launchctl`/`systemctl`/`sudo` first on PATH". conftest shims only the change verbs of `launchctl`/`systemctl` (`tests/conftest.py:31-33, 64-72`) and guards `Popen` (`:58-62`), with a session scratch HOME (`:81-84`). There is no `curl` or `sudo` shim (the sudo fake lives only in `tests/core/test_lucy_install.py`). `scratch_env` sets only `LUCYTOP_COLLECTOR_LABEL` (`structure_helpers.py:72-77`). Fix: either add `sudo`/`curl` to `CHANGES`-style shims (a short task) or describe what exists.
23. **§4.2 `llm_providers.yaml`**: the shape matches (`providers: [{name, cli?, probe?, count?, now, later}]`). But install.json records `providers` keyed by display **name** (`core/install.py:623`), so `id:` must flow there too. The `now:` texts ("nothing yet (Stage 3 gateway)") go stale with plan 20. Ports are seed defaults (127.0.0.1:11434/1234/8080/8000): discovery = probe these, so say they are seeds.
24. **§4.5 optimizer "its own `pending` table"**: it is rows with `state='pending'` in Lazy's `optimization` table in `catalog.sqlite3` (`lazy/optimize.py:44,123`), outside `state.sqlite3`. Fix the wording; the action row must reference a catalog id across databases.
25. **§4.10 `config/schema/tasks/*.json`**: a `config/schema/` folder beside the file `config/schema.yaml` invites confusion; no such folder exists. Fix: `config/data/schemas/tasks/`, or say it is new.
26. **§4.4 Lucy `ALLOWED` "generated from the catalog"**: `ALLOWED` is a literal tuple (`lucy/panes.py:25-28`) frozen by `security.json`. Generating it changes the guard's meaning. Fix: keep the literal and add a test that the catalog and `ALLOWED` agree (or re-record security.json with owner sign-off).
27. **§4.9 MCP keys**: `CONTROL_KEYS` still maps `"CC"` (`lucy/mcp.py:26`) and `panes.CC` exists in config. When Luke replaces CC, keep `CC` as the internal key (23: "internal pane keys stay") and map `luke` → it.
28. **23 (leaf section)**: "keeps the `@lucy_ctl_leaf` key name if the code still knows it". The code knows only `@lucy_ctl_{settings,services,prompts,meta,claude}`. Fix: drop the clause; the new pane gets a new key.
29. **23 §Plan 20 task runner** (lines ~117-119: "its own row and on/off… login service") vs 23 "Next phase approved" (collector child). Fix: annotate the earlier section "superseded by Next phase: child of the collector".

## 4. Gaps: decided in 23, not yet covered by any plan or design

- **Home and Control rebuild** (tile grid, 9 sections, the always-visible leaf pane, `w` new terminal, live views/Pad, one key-grammar table in config with a collision check, narrow mode): only named "design 27". The 19/24 interim renderers are its only input.
- **Lucy/Luke**: the right-column swap (tmux swap-pane between windows, F4/F9 focus rules), Luke's read-only MCP profile, `plan.handoff`/`plan.result` topics (plan 19's bus has no handoff schema), `<data>/plans/`, Luke default on Control, CC session-id reuse. No design yet. 19's box only renames roles.
- **F12 pause end to end**: designed in 24 §4.6 and plan 20 Task 2. Not covered: pausing **model loads** (Models·GPU), Luke→Lucy handoff queueing (no handoff exists before the Luke design), and `⏸` on the Control window before the rebuild.
- **Decisions UI**: the interim list is in plan 20 Task 10. Not covered: the real Decisions section (icons/ASCII fallback in `ui.icons`, `?` ask-Lucy, the `⚖` status-line click, "approve via Lucy" y/n beyond `approve()`) and closing **Lucy's own y/n questions** into Decisions.
- **Linux platform layer** ("design 26"): per-OS job adapters, Linux `CHECKS`, GPU vendors, a Linux-container CI. Nothing written; the installer is the only Linux-aware code.
- **Model servers & GPU**: server adapters, collector jobs, light/heavy MCP tools, the memory-headroom threshold, `iogpu.wired_limit_mb` display. No design.
- **Memories/novelty clustering** (stage 4): thresholds, cluster upkeep, "ask vs record". Listed as left-to-design.
- **Codex/gemini/opencode operator permission mapping** (plugins after a working Claude version): the contract only, in plan 20.
- **PRD leftovers from 25 §F**: coverage labels, journal integrity checks, LucyTop's own CPU/RAM as the Running header, MEM-02 states, KNO-03.
- **12 Nomenclature Q5** (does "Lucy" clash with the Shiny app?) is open.

## 5. Proposed sequence (prerequisites; owner decisions before each step)

**Step 0: Stage 2 follow-ups (one small branch, before plan 19)**
- *Silent first baseline*: in `plane/store.py:333` treat `last is None` like an old key scheme. Today a job with no prior history diffs against `[]` (`:336`) and writes every row as an "added" change, which also triggers a summary rebuild and lands in `brief()` changes. Test: the first write → 0 changes plus a `baseline: True` event. No owner decision.
- *`alive()` default*: fix the three default-scope callers (item 19) now, before any new heartbeat scope exists.
- *Deferred minors* worth doing now (the rest wait): CLI readers open the store read-only (T2: `connect()` can write/rename on a CLI read); `run_cli` catches `OSError` (T2); validate `collector.on_demand` and `store.evict_order` names against known jobs/`TIERS` (T9, T13; unknown evict names are silently ignored today); cache the dbstat walk while FULL (T13); VACUUM ⚠ text says the collector pauses (T13); fix stale `history.days` schema text (T13); add `metrics(minute)`/`changes(at)` indexes (T13); "versions eviction can drop a rollback target": document it or protect the previous active version (T13). The remaining minors (T3 git labels, T6 CLI text matching, T10/T11 probe nits, T14/T15 conftest/pgrep blind spots, T4 M5/M6/M8) wait for the files they touch.
- Owner: none (bug fixes); confirm the minors list.

**Step 1: Plan 19 doc pass, then build** (prereq: step 0 merged)
- First fix plan 19's text: items 1–13 above (paths, KINDS, TIERS, schema wildcards, fixtures, entry.json, base, docs path).
- **Owner decisions first**: (a) `claude.timeouts` become editable through `llm.profiles` (item 7); (b) fixture re-records for security.json (`events` added to ALLOWED/tools, DENIED + `llm.profiles.*.role|needs`); (c) remove the 5 shims now (lucy_panes, lucy_mcp, lazy_terminal, lazy_header, lazy_machine + `tests/structure/shims.yaml`, `cli.MOVED`, `access.OLD_SERVER`, keeping `cli.upgrade_command`). Prereq for (c): the owner confirms the live `lucytop-main` panes and `~/.claude.json` were reattached / `--claude-access on` re-run after the merge (`--claude-access status` reports an old path).
- Build Tasks 1–8 and 10. Task 9 shrinks to data/row functions only (per the box).

**Step 2: Plan 20** (prereq: plan 19 merged; gateway at `llm/gateway.py`)
- Before coding, fix 24's text (items 14–29) or mark 24 "superseded by plan 20 where they differ".
- **Owner decisions first**: (a) the generated-vs-literal `ALLOWED` (item 26) and the security.json diff for the 9 new tools + PostToolUse; (b) the child-runner rules (item 21: idle leave, lock) and the `alive()` scope semantics; (c) `billing` defaults per provider; (d) whether to extend the conftest sandbox with `sudo`/`curl` shims (item 22, recommended).

**Step 3: Design 26, local Linux platform layer** (prereq: plan 20). Owner: target distros, container CI image, GPU vendors in scope; whether `CHECKS` gets per-OS lists (a security-list change).

**Step 4: Design 27, Home and Control rebuild, plus the Lucy/Luke design** (prereq: steps 2 and 3 for the data functions). Owner: the tile set/order; the key-grammar table; the Lucy/Luke column mechanics (swap-pane vs join-pane, F4/F9 behaviour); Luke's provider; handoff auto-start (Claude's call in 23); the Shiny-app name clash (12 Q5); the leaf pane replacing in-pane leaf.

**Step 5: Model servers & GPU** (prereq: steps 3 and 4: Models·GPU section, platform adapters). Owner: the memory-headroom threshold; whether "start server" is heavy.

**Step 6: Plugins** (codex, gemini, opencode; Lucy/Luke on other CLIs), after a working Claude version. Owner: the per-CLI permission mapping sign-off.

Runs alongside every step: the effect check from plan 19 (usage baseline, collector CPU vs Stage 2's 7.2%), and keeping CLAUDE.md and the runbook current at each merge.
