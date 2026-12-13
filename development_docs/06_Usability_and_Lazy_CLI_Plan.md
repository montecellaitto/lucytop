# LucyTop — Usability Pass and Standalone Lazy CLI

> **Historical (Dec 13):** an earlier plan. Decisions: `23_Direction_Decisions.md`.

**Date:** December 10, 2026 · **Branch:** `feature/usability-lazy-cli` (from `main` at db9e81a)
**Reads with:** [05_Code_Assessment.md](05_Code_Assessment.md)

## 1. Situation

LucyTop works, but it feels clunky in use:
- "Back" does not always return to the previous screen.
- Resizing the terminal window leaves panes the wrong size.
- Long text is cut off or wraps badly, and you cannot always pan to read it.
- Headers, footers and key hints differ from view to view.

Lazy Terminal is also only easy to reach from inside LucyTop (F5). Running `python3 lazy_terminal.py` directly already starts a private tmux, but there is no command on PATH, no `--help`, and no Python version check. Lazy fails under macOS's built-in Python 3.9. It also assumes LucyTop's tmux session is named `main`.

## 2. Mission

1. Find and fix the usability problems in LucyTop's navigation, resize behavior, wrapping and panning, and formatting, **so that** the dashboard behaves predictably at any window size and every screen can be left the way it was entered.
2. Ship a `lazy` command that opens Lazy Terminal from any terminal in any folder, with no LucyTop running, **so that** the AI-assisted shell can be used on its own as a CLI tool.

## 3. Boundaries

**Do not:**
- Touch the live LucyTop session (tmux socket `lucytop-main`). All testing runs on separate sockets.
- Send natural-language prompts to Claude during UI testing. Lazy's approval flow is tested with shell input and `lazy off`. Any paid model call needs a reason.
- Change Lazy's safety semantics: the approval Enter guard, the checks allowlist, the classifier's fail-closed behavior, or the Claude CLI flags.
- Rewrite `overview()` or any other large function wholesale. Fixes stay surgical, because the unmerged `feature/lucytop-claude-yaml` branch also edits `lucytop.py` and the dashboard.
- Merge into `main` or push. The work stays on the feature branch for review.
- Install anything except one symlink, `~/.local/bin/lazy`.

**Raise immediately:**
- A fix that requires restructuring more than about 100 lines of one function.
- Any change that would alter what Lazy executes, or when it executes it.
- A finding that the live session was affected.
- Test failures that cannot be explained by the change.

## 4. Approach

### Phase 0 — Test harness (done)

- `LUCYTOP_SOCKET` environment variable (default `lucytop-main`) selects the tmux server, in `lucytop.py`, `lucy_apps.py` and `lucy_overview.py`. This lets a second, isolated LucyTop run next to the live one.
- Harness script (outside the repo): an outer tmux on socket `lucytest-outer` acts as a resizable terminal window. LucyTop runs inside it with `LUCYTOP_SOCKET=lucytest`.

| Command | Effect |
|---|---|
| `h.sh start W H` | Start the outer window at W×H with LucyTop inside |
| `h.sh size W H` | Resize the outer window, like dragging a terminal window |
| `h.sh keys …` | Type keys into the focused pane |
| `h.sh shot` | Capture the whole screen as text |
| `h.sh panes` | Show pane geometry, the active pane and zoom state |
| `h.sh stop` | Kill both test servers |

### Phase 1 — Discovery (three parallel testers; read-only)

Each tester uses its own socket pair and reports findings as: **screen**, **steps to reproduce**, **expected**, **actual**, **likely code location**, and **severity** (blocks / annoying / cosmetic). Prompts are in §7.

| Tester | Scope |
|---|---|
| A — Resize and pane sizing | Shrink and grow through 220×60 → 160×45 → 120×35 → 100×30 → 80×24 → back to 220×60. Check pane geometry against the layout rules, whether the original layout is restored, dead or lost panes, compact mode, Lazy header and feed panes, and zoom state across resizes. |
| B — Navigation and back | Every way into a screen (keys 1–7, Enter/z zoom, I / H explorer, L logs, M monitor, D report, V view, ?, link clicks) and every way out (Esc, q, Backspace, Left, the same key again). Does it return to the exact previous screen, focus, scroll and selection? Note dead-ends and inconsistent exit keys. |
| C — Wrapping, panning and format consistency | Long lines in panels, explorer, logs, report and monitor: truncated without an indicator, wrapped mid-word, or no horizontal pan. Compare headers, footers, key hints, scroll indicators (`1–10/27`), colors and the title style of each screen. |
| D — Lazy context loss and slow responses (added at the user's report) | What context each Claude call receives, and where it is truncated or reset (Ctrl-G, pane restart, timeouts, cancel, tmpdir cleanup). Every timeout, how many sequential `claude` processes one request spawns, and prompt size growth. Uses real stage timings from a read-only copy of `baseline.sqlite3` and a fake slow `claude` CLI, with no paid calls. The approval and safety semantics are out of scope for changes. |

### Phase 2 — Triage

- Merge the findings and remove duplicates.
- Rank by severity × frequency of use.
- Fix all "blocks" findings and the high-frequency "annoying" ones.
- List cosmetic findings and anything that needs a large refactor in §6 as deferred, each with a reason.

### Phase 3 — Fixes (one commit per theme)

1. **Back navigation.** One rule everywhere: **Esc goes back one level, and q leaves the current view.** Each view that opens another restores the caller's focus, zoom, scroll and selection.
2. **Resize.** The resize hook re-runs the layout rules from the current size and restores proportions when the window grows again. Compact mode toggles both ways. Zoom state survives.
3. **Wrapping and panning.**
   - Truncation is marked with `…`.
   - Detail views wrap at word boundaries.
   - Left and Right pan in any list whose lines are cut off, and a visible offset shows when it is panned.
   - Control characters are stripped before drawing, and before any `print()`, using one shared helper.
4. **Format consistency.** Shared header, footer and key-hint conventions in `lucy_layout.py`, applied where views diverge.

For each fix: reproduce it in the harness first, then apply the fix, then re-run the reproduction. Add a regression test where the logic is testable without a terminal.

### Phase 4 — Standalone `lazy` CLI

| Step | Change |
|---|---|
| 4.1 | New entry script `lazy` (Python, repo root, executable). Checks for Python 3.11+ and re-execs a suitable interpreter, or exits with a clear message. Resolves its own real path so a symlink works. |
| 4.2 | `lazy` with no arguments starts Lazy Terminal in the current folder, using the existing private-tmux path with mouse on and the status bar off. `--no-tmux` runs it directly in the current terminal. |
| 4.3 | Subcommands that work outside a Lazy shell: `lazy machine [refresh\|show]`, `lazy catalog [advice\|ID\|delete ID]`, `lazy timings [summary]`, `lazy doctor`, `lazy --version`, `lazy --help`. Inside a Lazy shell, the zsh `lazy` function keeps priority, so on/off and optimize keep working as before. |
| 4.4 | `lazy doctor` reports Python version, `claude` CLI path, tmux path, the data directory and its permissions, and whether Machine.md exists. |
| 4.5 | Decouple from LucyTop's session name. `publish`, `context`, the feed and the header read and write tmux options only when `LUCY_DASHBOARD` is set; in the standalone shell they use the current session instead of `main`. |
| 4.6 | Install: `ln -sf <repo>/lazy ~/.local/bin/lazy`. `~/.local/bin` is already on PATH, because Claude lives there. |
| 4.7 | Tests (`tests/test_lazy_cli.py`): help, version, the Python version gate, doctor output, subcommand dispatch, and that the standalone path never targets session `main`. |
| 4.8 | Documentation: a "Lazy CLI" section in `LucyTop-Plan.md`. |

### Phase 5 — Review and handover

- Run the full test suite.
- Re-run all reproduction steps.
- Do a final manual run of `lazy` from a clean shell in another folder.
- Run a code review over the branch diff and fix confirmed issues.
- Commit on the branch. Do not merge.

## 5. How we will know

**Done right (checked at delivery):**
- All tests pass, including the new ones.
- Every fixed finding has a reproduction that now passes in the harness.
- `lazy --help`, `lazy doctor` and `lazy` (interactive) work from `/tmp` in a fresh shell whose PATH has `/usr/bin/python3` (3.9) first.
- The live `lucytop-main` session is untouched.

**The right thing (checked over the next week of use):**
- No "it went somewhere I didn't expect" moments when backing out of views.
- After dragging the terminal window smaller and back, the layout looks like it did before.
- Lazy gets used outside LucyTop: Activity log entries appear from standalone sessions.
- If any of these fail, the fix list was the wrong one. Re-test the specific screen rather than patching symptoms.

## 6. Results and deferred items

### Fixed and verified in the test harness

| ID | Problem | Fix |
|---|---|---|
| A1 | Leaving tmux zoom after a window resize left squashed panes (Lazy header and feed 1 row tall) | Resize while zoomed is remembered; un-zoom re-runs the layout once, so it cannot loop |
| A2/A3/C11 | Status bar chose long or short labels by string comparison; narrow bars were bare letters | Numeric width tiers (long / short words / tiny), thresholds from the rendered widths |
| A4/C10 | Lazy header cut mid-word in narrow columns; two panes titled "Lazy Terminal F5" | Whole-word fitting with narrow variants; header pane retitled "Lazy · F5" |
| B1 | System-rail keys 1–7 typed into whatever view the dashboard had open | The dashboard marks itself busy in sub-views; rail keys then only move focus |
| B2 | "b back" in Report jumped to Ports | b returns to where Report was opened from |
| B3 | Esc in explorer search left the explorer | Esc restores the previous explorer screen |
| B4 | q meant "quit all" on the dashboard and "back" elsewhere | Esc, q and Backspace go back in every sub-view; on the dashboard q shows "Q quits LucyTop"; Q is the only quit |
| B5 | L in Logs and M in Monitor did nothing | The opening key closes the view again |
| B6/C8 | Zooming in or out reset the scroll position | Grid and zoom scroll positions are kept per panel |
| B7/C5 | Monitor/Report footers drawn over each other | Line cleared first; duplicate Quit button removed |
| B8 | "Esc back to dashboard" shown when it went elsewhere; hints cut in narrow panes | "Esc back" first, so it survives truncation |
| C1 | At 110 columns the rail was 10 wide: one letter per line, broken borders | Rail never below 22 columns; right-side text clipped with "…"; counters never overwrite corners |
| C2 | Words and identifiers split mid-word everywhere | Wrapping only at word boundaries; overlong tokens end in "…" (full value still shown on drill-down) |
| C3 | Text cut with no indication | Shared `fit()` helper adds "…" and strips control characters |
| C4 | Raw log panned past its end into a blank screen; no pan indicator | Pan bounded by content; `→+N` shown when panned |
| C6 | Zoomed panels silently dropped key hints | Clock drops first, then trailing hints; "Esc back" always kept |
| C7 | Help overlay overflowed at 110×32 | Aligned columns, "… N more" when cut |
| C9 | Process tree had no title | Title added |

### Lazy Terminal

| Problem | Fix |
|---|---|
| Every line typed with Lazy on spawned a `claude -p` call (about 1.7s) before anything ran, even `ls` | A local router decides instantly: commands run, English goes to Lazy, "how do I…" or `??` drafts a command. Only genuinely ambiguous lines (for example `rm old logs`, `kill it`) ask Claude. Checked against 69 real typed lines: agreement on all but 4, each explained. |
| No clear way to steer it | `?` always asks Lazy; `??` asks Lazy to write a command into the prompt for editing; Alt-Enter runs the line as typed; `lazy route <line>` shows the decision and why |
| **Answers were erased from the screen** right after being printed (the prompt redraw moved up one line and cleared it) | Prompt redraw left to zsh after output; explicit repaint only for Review proposals |
| A timeout, failure or Ctrl-C dropped the turn and any pending question, and left Reply mode | Turn kept as "interrupted"; pending question kept; the line stays in the prompt; "Press Enter to retry" |
| One hung call used the whole 120s budget | Each call gets 50s, then one automatic resend inside the 120s total (`LAZY_CALL_TIMEOUT`, `LAZY_TIMEOUT`) |
| Context lost on every pane restart or LucyTop restart | Conversation and any pending question saved (0600) and restored for 4 hours, with a visible "Context restored" notice; Ctrl-G or `lazy clear` forgets |
| An expired dashboard selection blocked requests (4 of 76 real requests failed this way) | Dropped with a notice; the request continues |
| Clarification flow unclear | Question shown highlighted with "Type your answer. Alt-Enter runs a shell command instead. Ctrl-G drops the question."; `Reply ›` prompt; `lazy status` shows the waiting question; `exit` still exits |
| The ambiguous-line check used the default (large) model | Uses `haiku` (`LAZY_CLASSIFY_MODEL`); answers unchanged unless `LAZY_MODEL` is set |
| Spinner gave no sense of time | Shows elapsed seconds and "^C cancel" |
| `activity.log` past 512 KB was rewritten with only the current request | Rotated to `previous.log` instead |
| Typed commands and their output were stored permanently in the catalog | Only requests to Lazy are catalogued |
| Lazy data files world-readable (644) | Created and tightened to 0600 |
| Lazy failed under macOS's Python 3.9 | `lucy_python.ensure()` switches to a 3.11+ interpreter or explains; also applied to `lucytop.py` |

### Standalone CLI

- `lazy` is installed at `~/.local/bin/lazy` (symlink to the repo).
- Commands: `lazy` (start in this folder, `-C DIR`, `--no-tmux`), `lazy route`, `lazy doctor`, `lazy machine [refresh|show]`, `lazy catalog`, `lazy timings [summary]`, `lazy clear`, `--version`, `--help`.
- It refuses to start inside an existing Lazy shell. It never acts on LucyTop's session; standalone and LucyTop keep separate saved conversations.

### Deferred

| Item | Reason |
|---|---|
| C12: Storage/CPU zoom value alignment; orphan comma in the Network zoom; IP split at narrow widths (`lucy_network.py`) | Needs a refactor of the zoom row builders |
| Let round 1 return a COMMAND directly (saves about 6s when no checks are needed) | Changes the agent protocol; worth doing next |
| Stream Claude output so the PLAN line shows within about 3s | Protocol change |
| One-shot `lazy ask "…"` | The agent loop is tied to a session and the zsh buffer |
| Minimum-size fallback layout below about 50 columns | Rare; layout returns correctly when grown |

## 7. Prompts

### 7.1 Discovery tester (template; one per scope A/B/C)

```text
You are usability-testing LucyTop, a curses + tmux macOS dashboard in ~/Documents/LucyTop
(branch feature/usability-lazy-cli). DO NOT edit any repo files. DO NOT touch tmux socket
"lucytop-main" (the user's live session). DO NOT type natural-language text into Lazy
Terminal (it calls a paid model); shell commands like `ls` are fine.

Harness: copy <scratch>/ux/h.sh to your own copy and change the socket names to
lucytest-<X> and lucytest-<X>-outer so you don't collide with other testers. Start with
`h.sh start 200 55`, wait ~6s, then drive it with h.sh keys / shot / panes / size / pshot.
Always `h.sh stop` at the end.

Scope: <A | B | C scope text from the plan>

Read the relevant code to understand intended behavior (lucytop.py, lucy_overview.py,
lucy_explorer.py, lucy_system_log.py, lucy_layout.py, lazy_header.py). For every
problem, report: screen, exact repro steps (h.sh commands), expected, actual (quote the
captured screen lines), likely code location file:line, severity (blocks / annoying /
cosmetic). Only report what you reproduced. Under 900 words.
```

### 7.2 Critical review of this plan

```text
Read development_docs/06_Usability_and_Lazy_CLI_Plan.md and the code it names. Assume
the plan will fail. Name (1) the most likely way it is misread or goes wrong and (2) the
most dangerous one, each with the concrete consequence and a one-line mitigation. Then
list anything the plan says that the code contradicts. Under 400 words. Do not edit files.
```

### 7.3 Fix verification

```text
For finding <ID>: run its repro steps in the harness on the current working tree; report
PASS/FAIL with the captured screen lines that show it. Then run python3 -m pytest -q.
```

### 7.4 Branch review

```text
Review the diff `git diff main...feature/usability-lazy-cli` in ~/Documents/LucyTop for
correctness bugs and regressions, especially: resize hook loops, key handling that
swallows keys other views need, curses errors on tiny windows, the lazy CLI interpreter
re-exec (infinite loop, wrong argv), and any change to what Lazy executes. Report
confirmed issues only, with file:line. Do not edit files.
```

## 8. Execution log

1. Harness built. A critical review found the resize hook still pointed at the live socket; fixed before any resize result was used. The live session was only queried, never changed.
2. Four testers ran in parallel (resize, navigation, wrapping and format, Lazy context and latency), on separate tmux sockets with no paid calls.
3. Mid-run additions from the user: context loss and slowness; distinguishing commands from instructions; keeping context and improving clarification. All folded into the Lazy work.
4. Dashboard fixes made by a separate engineer, file-disjoint from the Lazy work. Each was reproduced first and re-checked after.
5. Lazy changes tested end to end in a real terminal with a fake, deliberately slow Claude: instant commands, answers staying on screen, timeout keeping context, clarification reply, question restored after a full restart, `exit` in Reply mode.
6. Test suite: 94 → 123 passing (router, CLI, Python check, context retention, usability helpers). Stable over three consecutive runs.
7. Final independent review of the diff, then commit on the branch (not merged).

## 9. Rebased onto the YAML config (2026-12-11)

The first pass was built on `main`, which does not have the YAML config from `feature/lucytop-claude-yaml`, so its new settings were hardcoded. Branch `feature/usability-lazy-cli-yaml` merges this work on top of the YAML branch and moves those settings into config:

| Setting | Where |
|---|---|
| Lazy models, per-call and total timeouts | `config/lucytop.yaml` → `lazy.models`, `lazy.timeouts` (the `LAZY_*` environment variables still override) |
| How long context and a pending question are kept; selection age | `lazy.context` |
| Enter-to-approve guard delay | `lazy.approve_delay` (passed to zsh as `LUCY_APPROVE_DELAY`) |
| Minimum rail width; buttons dropped from the narrow status bar | `ui.layout.rail_min`, `ui.status_drop_narrow` |
| Router vocabulary (filler words, question words, reply phrases, write phrases, destructive commands) | `config/data/lazy_route.yaml` |
| tmux socket | `paths.tmux_socket`; `LUCYTOP_SOCKET` overrides it for tests |
| `lazy` CLI data folder | `paths.data_dir` |
