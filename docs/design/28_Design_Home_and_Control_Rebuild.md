# 28 · Design: Home and Lucy Control rebuilt

*Dec 13 2026, design partner. Status: **approved by the owner Dec 13 2026**. Almost every choice here was already decided by the owner in `23_Direction_Decisions.md` (sections "Overarching direction", "Home layout: a grid of live tiles", "One Decisions list", "Global pause on F12", "Lucy Control rebuilt as one view with sections", "One Lucy, plus a Planner" with its Lucy/Luke names, "A leaf pane in Lucy Control", "Live views in the leaf pane", "Luke and Lucy, modelled on how this project is built"). This document puts them together into one buildable design and settles what 23 left open. Where this design and 23 conflict, 23 wins.*

**Base:** after design 27 (build order in 23: 19 → 20 → 29 → 27 → **28** → model servers & GPU → plugins). It needs plan 19 (bus, journal, gateway, AI row renderers), plan 20 (actions/Decisions, F12 pause, tasks, tool catalog) and plan 29 (Knowledge rows, mind, Luke's memory tools).

## 1. Intent

The owner's goal is "a master control plane, one place where I can do everything", with "more visibility in real time of the different sections, something between a single rail and what we have now", and "do not overcomplicate this". Today Home is seven separate panes (Dashboard, Connections, Lucy, Lazy with two companions, Rail, Logs) and Lucy Control is five (Settings, Services & Tasks, Context & Prompts, Meta Prompter, Lucy Claude · Control), each with its own keys. The rebuild makes each window **one curses view plus the two things that must be real terminals** (Lazy's shell and the AI column), with **one key grammar** across both.

## 2. What the owner will see

### 2.1 Home

```
┌ LucyTop ─ host · ⚖ 3 · tasks 1▸ · Lucy idle · F12 ⏸ ────────────┬ Lucy · acts (F4) ─ Luke ●┐
│ ┌ Compute ──────────┐ ┌ Network ──────────┐ ┌ Logs ───────────┐ │                         │
│ │ CPU 23% ▁▂▅▃▂▁▂   │ │ en0 ↑1.2M ↓4.0M   │ │ 12:01 sshd …    │ │                         │
│ │ Mem 61% · GPU 8%  │ │ 14 listening      │ │ 12:01 docker …  │ │                         │
│ │ top: python 41%   │ │ VPN up · Wi-Fi ok │ │ 12:00 kernel …  │ │                         │
│ └───────────────────┘ └───────────────────┘ └─────────────────┘ │    the AI column:       │
│ ┌ Docker ───────────┐ ┌ Connections ──────┐ ┌ Storage · Apps ─┐ │    Lucy by default,     │
│ │ 4 up · 1 exited   │ │ 3 displays · BT 2 │ │ / 71% · 117 GiB │ │    F9 swaps in Luke     │
│ │ db 2% · web 11%   │ │ USB 4 · cam idle  │ │ Ghostty · Code  │ │                         │
│ └───────────────────┘ └───────────────────┘ └─────────────────┘ │                         │
├─ Lazy Terminal ─────────────────────────────────────────────────┤                         │
│ ~/Documents/LucyTop ❯ _                                         │                         │
└─────────────────────────────────────────────────────────────────┴─────────────────────────┘
```

- **The grid** is one curses view (`ui/home.py`), 2×3 tiles at full size. Tile set and order come from config (`ui.home.tiles`), built from today's panel definitions (`ui.panels`) plus Logs and Connections, which become tiles instead of panes. Each tile shows a few live lines and a sparkline where it helps, read from the store; nothing in a tile ever runs a command.
- **Enter** zooms a tile to the whole grid area, showing that panel's existing detail views (explorer, services, network, docker, logs, connections) in full. **Esc** returns. **`p`** pins the zoom so a refresh or a click elsewhere keeps it.
- **Lazy** runs full width under the grid, with its banner and feed companion panes kept as today (`rejoin_companions()` keeps them in Lazy's area).
- **The AI column** on the right shows Lucy by default.
  - F4 brings Lucy into it and F9 brings Luke. Pressing the shown one's key again returns focus to the previous pane.
  - Both conversations stay alive: each is its own tmux pane, swapped into the column (§4.3). The title shows who is in it, with the other's state beside it (busy, or ● a waiting handoff or result).
- **The status line** keeps today's clickable F-key tabs and adds, on the right (where plan 20 already puts ⚖ and ⏸; moved, not duplicated):
  - the host;
  - `⚖ n` Decisions: yellow when one expires soon, red when a `deletes` item waits; clicking it opens Lucy Control → Decisions;
  - the task runner (running and queued);
  - Lucy and Luke busy or idle;
  - `⏸ PAUSED` when F12 is on.
- **Narrow terminals:** tiles fall to one line each, then to a single list. The grid, Lazy and the AI column are never removed. Below a minimum width the AI column narrows first, then Lazy's height.

### 2.2 Lucy Control

```
┌ Lucy Control ─ ⚖ 4 │ ⏸ F12 ───────────────────────────────────┬ Luke · advises (F9) ─ Lucy ┐
│ 0 Decisions  4 │ ● ✎ safe    draft prompt lazy_answer         │                            │
│ 1 Running      │   ⬇ spends  pull qwen3:32b (19 GB)           │                            │
│ 2 Activity     │   ▶ safe    command: brew upgrade tmux       │                            │
│ 3 AI           │   🗑 deletes prune 3 GB of history  ◷ 4m      │                            │
│ 4 Models·GPU   ├──────────────────────────────────────────────┤                            │
│ 5 Context      │ leaf: the selected item, live                │                            │
│ 6 Knowledge    │ (diff, plan, config, live view …)            │                            │
│ 7 Settings     │ e edits in place · w opens in a new window   │                            │
│ 8 Plans        │                                              │                            │
└────────────────┴──────────────────────────────────────────────┴────────────────────────────┘
```

- **One curses view** (`ui/console.py`) holds the section list (full height, left) and the selected section's list (middle, top).
- **A real leaf pane** sits under the list (middle, bottom), running `leaf --watch` on the selected item's document. It is always visible.
- **The AI column** on the right shows Luke by default; F4 brings Lucy.
- **Sections** (from 23):

| # | Section | Holds | Comes from |
|---|---|---|---|
| 0 | Decisions | everything waiting on the owner, with risk colour and word, state markers, expiry | plan 20 actions; Meta Prompter drafts; Lucy's unanswered y/n; native tool calls |
| 1 | Running | collector, librarian, task runner, each task, bus, journal, model servers, transcript readers; LucyTop's own CPU, memory, store size as a header; `⏸ PAUSED` banner | today's Services & Tasks rows (Summary, Store, Claude Code access, Install) plus plans 19/20/29 rows |
| 2 | Activity | the journal timeline | plan 19 |
| 3 | AI | one row per role (lucy, luke, lazy, classify, summary, optimizer, librarian): provider and model, fallbacks, ready or why not, usage; expanding shows prompt, context recipe, preview | plan 19 row renderers, plan 20 recipes |
| 4 | Models·GPU | model servers, models, GPU and memory | the model-server stage; until then the section shows the GPU from the platform layer and "no model servers yet" |
| 5 | Context | summary spec, runbook, shared prompts, layers and versions | today's Context & Prompts |
| 6 | Knowledge | Librarian, Memories, Mind, Asks; recipes and shortcuts later | plan 29 Control rows |
| 7 | Settings | the full settings list, the fallback for everything | today's Settings |
| 8 | Plans | Luke's plans with live step state; the project's design docs and plans | 23 "A leaf pane" |

- **F8 opens on Decisions** when it isn't empty, otherwise on the last section used.
- The Meta Prompter's draft list becomes part of Decisions. Asking for a change is `?` on any row, which types the request into the AI column after the same pane checks the Meta Prompter's `n` does today.

### 2.3 Live views in the leaf pane

Generated Markdown under `<data folder>/views/`, rewritten when the state behind it changes (on bus events, never on a timer, no model call), shown with `--watch`:
- **config in motion** for a selected setting, prompt or recipe;
- **plan progress** for a Luke plan (checklist plus a Mermaid flowchart with step states from `plan.handoff`/`plan.result`);
- **system diagrams:** task queue, bus publishers and subscribers, AI wiring, a selected process tree;
- the **state of mind** (plan 29's `mind`): the working sets of both voices, the shared monologue tail, pending asks.

`w` opens any of them in a new terminal window (`ui.control.terminal`: default from `$TERM_PROGRAM`; on Linux the desktop's default terminal).

## 3. One key grammar

From 23, as one table in config (`ui.keys`), checked once at start and by a test for collisions within each scope:

| Key | Meaning | Key | Meaning |
|---|---|---|---|
| Enter | open / zoom | Esc, `q` | back |
| `e` | edit | `=` | set a value |
| `o` | on / off | `g` | run / test / load |
| `s` | stop / unload | `a` | approve |
| `x` | reject | `d` | diff |
| `v` | versions | `u` | undo (restore a version) |
| `/` | find | `?` | ask Lucy (23): types into Lucy, bringing her into the AI column if Luke is shown |
| `0`–`8` | sections (Control) | Space | hold (freeze refresh) |
| `p` | pin a zoomed tile (Home) | `w` | open in a new terminal window |
| F1 | help: this table, for the current pane | F12 | pause / resume everything (tmux root key) |
| F2 | Home | F3 | Connections tile (zoomed) |
| F4 | Lucy in the AI column | F5 | Lazy |
| F6 | the grid | F7 | Logs tile (zoomed) |
| F8 | Lucy Control | F9 | Luke in the AI column |

- "Always allow" (for a Decision kind) has its own key, `A`, never `a`.
- Every destructive key keeps the `⚠` confirmation, and the MCP guard still refuses `y`, clicks and `Q` while a confirmation is up.
- **F-keys keep what they do today**, only re-pointed where a pane became a tile: F2 Home, F3 zooms the Connections tile, F5 Lazy, F6 the grid (the Rail's panels are tiles now), F7 zooms the Logs tile, F8 Lucy Control. Added by 23: F4 Lucy and F9 Luke in the AI column, F1 help, F12 pause. `?` means "ask" (23), so help is F1.
- **Mouse:** click a tile to select it, double-click to zoom, click a section, click a row, click the status line's `⚖` to open Decisions, and click the AI column title to swap the voice. The panes keep decoding SGR mouse sequences in `read_key` as today.

## 4. How it is built

### 4.1 Panes and processes

| Window | Panes after the rebuild | Started by |
|---|---|---|
| Home (`main:LucyTop`) | grid view, Lazy (with its banner and feed companions), AI column | `--home`, `--lazy`, the voice launchers |
| Lucy Control (`main:Control`) | console view, leaf, AI column | `--console`, `leaf --watch`, the voice launchers |

- One `ui/home.py` replaces `ui/overview.py --main-pane`, the Rail (`--rail`), the Connections pane and the Logs pane. Their drawing code is reused as tile and zoom renderers; detail views (`ui/explorer.py`, `services.py`, `network.py`, `docker.py`, `system_log.py`) are kept and called from the zoom.
- One `ui/console.py` replaces the four Control panes. Today's row and data functions in `ui/control.py` become section renderers (the pool, the swap-in on the next tick, `lucy_settings` writes and the stable-save watch are kept). `ui/control.py` keeps its public functions until the shims are removed.
- **Reads stay on the pool.** Neither view ever blocks on the store, a launchctl/systemctl call, a model or the bus. Tiles show the last reading and its age.

### 4.2 Keys the live session relies on

Internal pane keys are never renamed (CLAUDE.md, 23). Mapping:

| Old key | After the rebuild |
|---|---|
| `Home` (Dashboard) | the grid view |
| `Rail`, `T` (Connections), `Logs` | the same grid view (tiles Machine/Storage, Connections, Logs) |
| `B` (Lazy) and its `feed`/`header` companions | unchanged |
| `C` (Lucy) | Lucy's pane, wherever it is shown |
| `CC` (Lucy Claude · Control) | **Luke's pane**: the slot and session-id machinery are reused, the old CC conversation ends (23) |
| `Control`, `@lucy_ctl_settings`/`services`/`prompts`/`meta` | the console view; each old key maps to its section |

- MCP `read_pane` and `layout` take the old keys and the new section and tile names; `read_pane("services")` returns the Running section. `dashboard_key` and `dashboard_click` work on the grid and console views with the same guard.
- `restore_main()` and `control_page()` upgrade an old layout **once**, by title, as they do today with `RENAMED`. The old panes are closed only after the new view is up and the voices have been moved into place, so the AI conversations never restart. A failed upgrade leaves the old layout running and says so in Logs and Running.

### 4.3 The AI column: two voices, one column

- Both voice panes always exist, one in each window's AI column (Lucy on Home, Luke on Control by default). Switching is `tmux swap-pane` between the two windows' columns, so nothing restarts and each conversation is the same on both windows.
- Each window remembers which voice it shows (`@lucy_voice_home`, `@lucy_voice_control`; defaults Lucy on Home, Luke on Control).
- A tmux pane can be in only one window, so the voice not shown in one window is the one shown in the other; going to a window brings the voice it last showed back with it.
- The column width comes from `ui.layout.ai_share` (default 0.36, at most 100 columns).

### 4.4 The status line

- Today's `status-format` with the F-key tab strip stays; the new items go on its right end, on both windows, refreshed by the collector's bus events (`tmux refresh-client -S` from a small subscriber on the pool), never by polling the store from tmux.
- Values come from one cached file, `<data folder>/status.line`, written by the subscriber: Decisions counts, task runner, voice states and the pause flag.
- A click on `⚖` runs a tmux binding that selects `main:Control` and Decisions.

### 4.5 Leaf pane

- A real tmux pane running `leaf --watch <file>`. Selecting a row writes or chooses that row's document and respawns the pane on it (`respawn-pane -k`), debounced so arrowing through a list doesn't churn.
- Editing settings, prompts and configs edits a copy, saved through `lucy_settings` by the existing stable-save watch (plan 14), never straight to the repo's `config/`. Plans and plain documents are saved as files.
- When leaf isn't installed, the pane shows the document with `less -R` (view only) and `e` opens `$EDITOR`, as today's fallback.

### 4.6 Luke

Luke is built in this stage, as decided in 23; plans 19, 20 and 29 only give him a role, catalog entry and memory tools.
- **Launcher:** the old `CC` slot, its session-id machinery and its launcher (`lucy/panes.py --launch CC`), with a Luke prompt (`config/prompts/luke.md`, replacing `lucy_control_claude.md`) plus the runbook and `meta_prompter.md`.
- **Tools:** LucyTop's catalog tools, with the same pre-allowed list as Lucy (actions still go through drafts, Decisions and light/heavy); **no native shell or file tools** (23, "Lucy's own shell and file tools"). He executes himself only when the owner explicitly asks; otherwise he hands off. His `claude_args` and `ALLOWED` diff goes into `security.json` for the owner's approval.
- **Handoff:** Luke publishes `plan.handoff` on the bus (what, why, a pointer to the plan file); Lucy's pane receives it as a request, after the same pane checks the Meta Prompter's `n` uses today, and answers with `plan.result`. Both are journaled. A handoff is information for Lucy, never the owner's approval (23).
- **Plans:** Markdown files under `<data folder>/plans/`, written by Luke; their step states come from `plan.result` and fill the Plans section and the plan-progress live view.

### 4.7 MCP on the rebuilt panes

- `read_pane` with an old key (`T`, `Logs`, `Rail`, `services`, `prompts`, `meta`, `settings`) renders that tile's zoom view or that section off-screen and returns it, without changing what the owner sees.
- `dashboard_key` and `dashboard_click` act on what is on screen, as today, with the same guard.

### 4.8 Decisions on Home

Nothing is approved on Home (23). The status line shows the count, and a click or F8 opens Decisions. Lucy can list and approve through `approve(id)`, which always shows the owner the exact action as a y/n; command rows can't be approved through Lucy. Lazy's `a` on a command row puts it into Lazy's prompt.

## 5. Goals, non-goals, anti-goals

**Goals**
1. Home and Lucy Control are each one curses view plus the real terminals they need.
2. One key grammar across both, with F1 help showing it per pane.
3. Every background process visible and manageable in Running; everything waiting on the owner in Decisions.
4. The two voices in one column, switchable, never restarted.
5. Live views in leaf, updated by events.
6. An upgrade from today's layout that never restarts a conversation or Lazy's shell (its companions are unchanged).

**Non-goals**
- New collector jobs or data: the rebuild only displays what plans 19, 20, 29 and design 27 provide.
- Remote hosts (Stage 6), plugins, model-server control (next stage; its section shows a placeholder until then).
- Themes or colour configuration beyond today's.

**Anti-goals**
- A view that blocks on I/O or a model.
- Approving anything outside Decisions or a y/n the owner sees.
- Renaming internal keys or breaking MCP `read_pane` for existing callers.
- More panes, more modes or a second key grammar.

## 6. Calls left to the builder

Implementation only, nothing the owner sees differently from 23: the status line as a tmux `status-format` fed by a bus subscriber (§4.4), leaf respawned per selection with a debounce (§4.5), `ui.layout.ai_share`, and the Models·GPU section showing the GPU and "no model servers yet" until that stage.

## 7. Build order (for the plan)

1. Key table in config, its collision test, and F1 help rendering (no UI change yet).
2. `ui/home.py`: grid, tiles, zoom and pin, using existing renderers; behind `ui.home.enabled` (off) so the old layout stays until step 7.
3. `ui/console.py`: sections 0–8 from today's Control rows and the plans' row renderers.
4. Leaf pane management and live views (`views/`, event-driven writers).
5. Luke (launcher, prompt, tools, handoff, plans) and the AI column: swap between windows, F4/F9, defaults, titles.
6. Status line subscriber and `status.line`.
7. Layout upgrade in `main_page`, `restore_main` and `control_page` (old → new, by title, voices moved first); `ui.home.enabled` on by default; key mapping for MCP.
8. Narrow-terminal behaviour, mouse, runbook and prompt updates (keys per pane, recipes), CLAUDE.md layout table, `12_Nomenclature.md`.
9. Remove the replaced panes' start paths after a live check (the owner's yes, as with the shims).

## 8. Testing

- Curses views rendered into a fake screen at several sizes (full, laptop, narrow) and compared to golden text.
- Layout tests drive a scratch tmux server (`LUCYTOP_SOCKET`, scratch HOME and PATH without `claude`, fake voice launchers) through: fresh start, upgrade from today's layout, upgrade from an older one, reattach, voice swaps on both windows, Control rebuild, a failed upgrade.
- MCP `read_pane`/`layout`/`dashboard_key` tests for old and new keys.
- Never on `lucytop-main`.

## 9. For the owner

1. **Approve design 28.** It adds nothing beyond 23: the grid and sections as agreed, F-keys as today plus F4/F9/F1/F12, `?` = ask.
