# Home and Lucy Control rebuild (Track R) Implementation Plan: task checklist

> **For agentic workers:** use superpowers:subagent-driven-development or superpowers:executing-plans; follow `docs/design/11_Agent_Development_Framework.md`. Checkbox steps per task: failing tests → see them fail → implement → full suite → commit.

**Goal:** Home becomes one grid view plus Lazy and the AI column. Lucy Control becomes one sectioned console (sections 0–8) plus a live leaf pane and the AI column. Luke is built, the Lucy/Luke swap works (F4/F9), and one key grammar lives in config.
**Architecture:** new `ui/home.py` (grid, tiles, zoom, pin) and `ui/console.py` (section list, section body). Sections live in `ui/sections/*.py`, one module each, and call today's `ui/control.py` row and data functions. `ui/control.py` is not edited until T10. The key table is in `core/keys.py`. Voices are in `ui/column.py`. Live views are in `plane/views.py`, reusing `knowledge.mind.write_view`. The status line is in `plane/statusline.py`.
**Tech Stack:** Python 3.11+, curses, tmux, leaf, sqlite3; no new dependencies.
**Spec:** `28_Design_Home_and_Control_Rebuild.md` (all of it); `23_Direction_Decisions.md`, "Beta scope widened" and Build order item 4; `12_Nomenclature.md` for names.
**Base:** `main` after plan 29 merges. Branch `feature/r-rebuild`. It merges last, after Track M and Track K.
**Not in this plan:** model-server control (Track M), the Mind window itself (Track K), plugins, Linux (27), remote hosts, themes, and the upgrade of a live layout.

**Execution corrections:** none yet. Corrections found during the build go here and win over the task bodies. Already applied (owner, relayed): there is no live-session compatibility, so design 28 §4.2's "upgrade once by title, voices moved first" and §8's "upgrade from today's / an older layout" tests are dropped. Build the fresh layout only. Old pane keys survive only as aliases (MCP `read_pane`/`layout`, `@lucy_<key>` names).

## Global Constraints
- Keep LucyTop's look: `palette()`, `ui.icons`, risk colours, F-key tab strip. **F8 Control is the master control pane:** everything managed gets a surface there.
- Everything tunable goes in `config/lucytop.yaml` + `config/schema.yaml` + `config/README.md`, keys included (`ui.keys`, `ui.home.*`, `ui.layout.ai_share`, `ui.control.terminal`, `ui.leaf.debounce_ms`). Security lists stay in code: `ALLOWED`, Luke's tuple, the guard, `DENIED`.
- Never freeze: every read goes on the view's pool with a bounded wait. Views show the last reading and its age. tmux calls are bounded by `ui.marks_timeout`.
- Destructive acts sit behind the `⚠` y/n guard. The MCP guard still refuses `y`, clicks and `Q`. Rows are bound by key (item id), never by position.
- Discover, don't hard-code: tiles come from `ui.panels`, sections from a registry, the terminal from `$TERM_PROGRAM`.
- Unit tests use the existing fake tmux (`tests/ui/test_lucy_control.py::FakeTmux`, `tests/layout/test_lucy_main.py::fake_tmux`) and `drive_view`. Both move to `tests/ui/helpers.py` in T1. Layout tests use **one** shared scratch tmux fixture, `tests/layout/conftest.py::scratch_tmux`: random `LUCYTOP_SOCKET`, scratch HOME/PATH without `claude`, fake voice launchers, `slow`. Never `lucytop-main`.
- Structure fixtures (`module_map.yaml`, `surface.json`, `entry.json`, `pane_commands.json`, `security.json`) are re-recorded deliberately in the task that changes them, with the diff in the report. The `security.json` diff goes to the owner.

## Review Focus (per-task review only for T5 Luke's tools and T1 key guard; others reviewed at set merge)
1. Luke is launched with any native tool, or with a pre-allowed tool outside the owner-approved list. Test: `test_luke_argv_no_native_tools`.
2. A grammar key collides in a scope, or a destructive key loses its `⚠`. Tests: `test_keys_no_collision_per_scope`, `test_destructive_keys_confirm`.
3. A view blocks on the store, launchctl, the bus or a model. Test: `test_views_never_block` (serial).
4. A `plan.handoff` is treated as the owner's approval. Test: `test_handoff_never_approves`.

## Parallel sets (by file; no two sets touch the same file)
| Set | Tasks | Files owned |
|---|---|---|
| **K** key table + F1 | T1 | `core/keys.py`, `ui/help.py`, `config` `ui.keys`, `tests/ui/helpers.py` |
| **G** grid/console | T2, T3 | `ui/home.py`, `ui/console.py`, `ui/sections/__init__.py` |
| **S** Control sections | T4a, T4b | `ui/sections/{decisions,running,activity,ai}.py`; `ui/sections/{models_gpu,context,knowledge,settings,plans}.py`, `ui/sources.py` |
| **V** AI column + Luke | T5, T6, T7 | `lucy/panes.py`, `lucy/mcp.py`, `llm/tools.py`, `config/prompts/luke.md`, `plane/handoff.py`, `ui/column.py` |
| then serial | T8 → T9 → T10 → T11 | `plane/views.py`, `ui/leafpane.py`; `plane/statusline.py`, `core/marks.py`; `cli.py`, `ui/control.py`, `lucy/mcp.py` read_pane; docs |

K goes first, because it is small and everyone consumes `keys.lookup`. G, S and V then run in parallel. S codes against the `Section` protocol from T3, which is stubbed in T1's commit so S can start early.

---

- [ ] **T1 Key table, collision guard, F1 help (Set K).**
  - Files: create `core/keys.py`, `ui/help.py`, `tests/core/test_keys.py`, `tests/ui/helpers.py` (moved `FakeTmux`, `fake_tmux`, `drive_view`, `Screen`). Modify config `ui.keys` (scopes `common`, `home`, `control`, `fkeys`), schema, README, `ui/sections/__init__.py` (stub `Section` protocol only).
  - Interfaces: `keys.table() -> dict[scope, dict[key, verb]]`, `keys.lookup(scope, key) -> verb | None`, `keys.check() -> list[str]` (collisions; run once at start), `DESTRUCTIVE: frozenset[verb]` (in code), `help.lines(scope, width) -> list[str]`.
  - Tests: `test_keys_no_collision_per_scope`, `test_always_allow_is_A_not_a`, `test_destructive_keys_confirm`, `test_fkeys_as_today_plus_f1_f4_f9_f12`, `test_help_renders_scope_table`.
  - Commit: `feat(ui): one key grammar in config, collision check, F1 help`.
- [ ] **T2 Home grid (Set G).**
  - Files: create `ui/home.py`, `tests/ui/test_home.py`, goldens under `tests/fixtures/home/`. Config `ui.home.{enabled,tiles,min_tile_w}`.
  - Interfaces: `Home(pool, clock)` with `tick()`/`key()` (never I/O); `tile_lines(name, samples, w, h)` wraps `overview.panel_rows`; `zoom(name)` calls the unchanged `explorer`/`services`/`network`/`docker`/`system_log`/connections views; pin with `p`.
  - Tests: `test_grid_2x3_from_config`, `test_tiles_reuse_panel_rows`, `test_enter_zooms_esc_returns`, `test_pin_survives_refresh`, `test_tile_shows_age_never_runs_command`, `test_grid_golden_full_laptop_narrow`.
  - Commit: `feat(home): one grid view of live tiles with zoom and pin`.
- [ ] **T3 Console shell (Set G).**
  - Files: create `ui/console.py`, `tests/ui/test_console.py`. Finish `ui/sections/__init__.py`.
  - Interfaces: `Section` protocol (`name`, `index`, `load(pool) -> Future`, `lines(data, w, sel)`, `rows(data) -> list[key]`, `act(verb, key) -> Confirm | Future | None`, `doc(key) -> Path`). `REGISTRY` is discovered from the `ui.sections` modules. `Console.open_section()` opens Decisions when it is non-empty, else the last section used (`@lucy_ctl_section`).
  - Tests: `test_digits_switch_sections`, `test_f8_opens_decisions_when_nonempty`, `test_selection_bound_by_key_after_reload`, `test_confirm_guard_shared`, `test_console_golden_sizes`.
  - Commit: `feat(control): one console view with sections`.
- [ ] **T4a Sections 0–3 (Set S).**
  - Files: create `ui/sections/{decisions,running,activity,ai}.py`, `tests/ui/test_sections_a.py`.
  - Interfaces: these call `control.meta_lines`/`decision_row`/`load_meta`/`_decide`, `manage_lines`/`running_lines`/`knowledge_lines` with `running_row`/`knowledge_row`/`mind_row` (plan 29 Librarian, Mind and Thoughts rows), `journal_view`, `ai_lines`/`ai_data`. Running gets a header (LucyTop CPU, mem, store size) and the `⏸ PAUSED` banner. `?` goes to `column.ask_lucy`.
  - Tests: `test_decisions_rows_icons_risk_state`, `test_decisions_A_always_allow`, `test_running_lists_collector_librarian_runner_tasks_bus`, `test_running_pause_banner`, `test_activity_journal_timeline`, `test_ai_role_rows_lucy_luke_lazy_librarian`.
  - Commit: `feat(control): Decisions, Running, Activity and AI sections`.
- [ ] **T4b Sections 4–8 and the stubbed data interface (Set S).**
  - Files: create `ui/sections/{models_gpu,context,knowledge,settings,plans}.py`, `ui/sources.py`, `tests/ui/test_sections_b.py`.
  - Interfaces: `sources.models_gpu() -> dict` (stub: platform GPU plus "no model servers yet"; Track M replaces the body only), `sources.mind_window() -> dict | None` (stub: None, so the Knowledge row reads "Mind window: not built"; Track K replaces it), `sources.plans() -> list[dict]` (files in `<data>/plans/` plus `docs/design/*Plan*`). Context reuses `prompt_lines`/`version_lines`/`_restore`. Settings reuses `settings_lines`. Knowledge reuses the plan 29 rows.
  - Tests: `test_models_gpu_stub_says_no_servers`, `test_sources_stub_names_are_stable`, `test_context_versions_restore_confirm`, `test_settings_quick_edit_via_lucy_settings`, `test_plans_lists_luke_and_design_docs`.
  - Commit: `feat(control): Models·GPU, Context, Knowledge, Settings and Plans sections`.
- [ ] **T5 Luke (Set V; per-task review).**
  - Files: modify `lucy/panes.py` (`CC` → Luke: `PROMPTS[CC]="luke"`, title `Luke · advises` (renamed "Luke · plans", 23 Dec 14), `LUKE_ALLOWED` = `tools.allowed("luke")` literal tuple, argv without native tools), `llm/tools.py` (luke holdings), `lucy/mcp.py` (`plan_handoff`, `plan_status`); create `config/prompts/luke.md` and delete `lucy_control_claude.md`; `tests/lucy/test_luke.py`; `security.json`.
  - Tests: `test_luke_argv_no_native_tools`, `test_luke_allowed_equals_catalog`, `test_luke_session_id_own_slot`, `test_luke_prompt_has_runbook_and_meta`.
  - Commit: `feat(lucy): Luke in the CC slot with catalog tools only`.
- [ ] **T6 Handoff and plans (Set V).**
  - Files: create `plane/handoff.py`, `tests/plane/test_handoff.py`.
  - Interfaces: `handoff(what, why, plan_path) -> id` publishes `plan.handoff` (journaled). `deliver(tmux)` types into Lucy after the pane checks (`control.send_request`). `result(id, step, state, text)` publishes `plan.result`. `steps(plan_path) -> list[{step, state}]`.
  - Tests: `test_handoff_published_and_journaled`, `test_handoff_delivered_after_pane_checks`, `test_handoff_never_approves`, `test_result_updates_step_state`, `test_paused_holds_handoff`.
  - Commit: `feat(plane): plan.handoff and plan.result between Luke and Lucy`.
- [ ] **T7 AI column swap (Set V).**
  - Files: create `ui/column.py`, `tests/layout/test_column.py` (`scratch_tmux`).
  - Interfaces: `show(window, voice)` (`swap-pane` between the windows' columns; the second press of the same key returns focus to the previous pane); `@lucy_voice_home`/`@lucy_voice_control` (defaults Lucy/Luke); `title(window)` shows the other voice's state; `ask_lucy(text)`; width from `ui.layout.ai_share`.
  - Tests: `test_f4_f9_swap_never_restarts`, `test_second_press_returns_focus`, `test_defaults_lucy_home_luke_control`, `test_title_shows_other_voice_state`.
  - Commit: `feat(layout): the AI column with Lucy and Luke swapped by F4/F9`.
- [ ] **T8 Leaf pane and live views.**
  - Files: create `ui/leafpane.py`, `plane/views.py`, `tests/ui/test_leafpane.py`, `tests/plane/test_views.py`.
  - Interfaces: `leafpane.follow(path)` (`respawn-pane -k`, debounced by `ui.leaf.debounce_ms`; `less -R` fallback); `open_window(path)` uses `ui.control.terminal`. `views.subscribe()` writes config-in-motion, plan-progress (Mermaid from T6), system diagrams and mind (plan 29's `mind.md`/`thoughts.md`, which are linked, not rewritten) through `mind.write_view`, on bus events only.
  - Tests: `test_follow_debounced`, `test_no_leaf_falls_back_to_less`, `test_edit_saves_via_lucy_settings`, `test_views_rewritten_on_event_not_timer`, `test_plan_progress_mermaid_states`.
  - Commit: `feat(control): leaf pane and event-driven live views`.
- [ ] **T9 Status line.**
  - Files: create `plane/statusline.py`, `tests/plane/test_statusline.py`; modify `core/marks.py` (it moves into this module; no duplicates).
  - Interfaces: `write(db)` → `<data>/status.line` (host, `⚖ n` coloured, tasks, voices, `⏸`); a pool subscriber runs `refresh-client -S`; `⚖` click binds to Control → Decisions.
  - Tests: `test_status_line_values_and_colours`, `test_refresh_on_events_only`, `test_decisions_click_binding`.
  - Commit: `feat(layout): status line fed by a bus subscriber`.
- [ ] **T10 Layout, old keys, retire old panes.**
  - Files: modify `cli.py` (`main_page`/`restore_main`/`control_page`/`reflow_main`/`size_main`: fresh new layout only), `lucy/mcp.py` (`read_pane`/`layout` aliases `Home`/`Rail`/`T`/`Logs` → tile, `settings`/`services`/`prompts`/`meta` → section, `CC` → Luke, rendered off-screen), `ui/control.py` (drop the four pane entry points and keep the row functions), `tests/layout/test_lucy_main.py`, structure fixtures.
  - Tests: `test_fresh_layout_home_and_control`, `test_reattach_keeps_voices_and_lazy`, `test_read_pane_old_keys_map`, `test_dashboard_key_guard_on_new_views`, `test_views_never_block`, `test_narrow_ai_column_then_lazy`.
  - Commit: `feat(layout): Home and Control rebuilt; old pane keys mapped`.
- [ ] **T11 Mouse, narrow terminals, docs, live check.**
  - Mouse: tile, section and row clicks; a click on the AI title swaps.
  - Docs: CLAUDE.md layout table; `config/lucy_runbook.md` (keys per pane); `12_Nomenclature.md`; a line in 23.
  - Live check: scratch socket, then cleanup.
  - Commit: `docs: Home and Control rebuild delivered`.

## Open questions (owner ruling)
1. Today's row-specific keys clash with the grammar: Store `p` prune vs Home `p` pin, `v` compact vs versions, `u` upgrade vs undo, `b` rebuild, `f` refresh, `r` reset. Proposal: all of them become `g` (run) on their own row, behind `⚠`.
2. Luke's pre-allowed list: design 28 says "the same as Lucy", while `tools.py` gives role `luke` a subset. Which wins? The answer is the `security.json` diff.
3. Where Track K's Mind window opens from: a Knowledge row (proposed) or a Home tile.
