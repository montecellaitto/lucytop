# 39 · External app control, and full control of collector sources

**Status:** draft for discussion with the owner. **After the beta.** Nothing here is in the beta.
**Date:** Dec 14
**Owner's request:** "start making a plan for external app control via cli, keyboard input and clicking and feedback from screen and process and complete control over all the collector source settings" → "post beta"
**Builds on:**
- 10 (architecture);
- 11 (agent rules);
- 23 (direction; it wins on conflict);
- 24 (tool catalog);
- 26/29 (knowledge, guard);
- 27 (Linux platform layer);
- 28 (Control sections, key grammar);
- 32 (grammar of thought);
- 34 (model-server actions, which set the pattern for light vs heavy).

## 0. Why this belongs in a control plane

LucyTop already sees the machine (the collector) and acts on its own panes. These two pieces close the loop:
- **Part A:** act on **other apps** and see the result. This is the plane's hands and eyes beyond its own windows.
- **Part B:** make **every collector source** visible and adjustable from Lucy Control. This is the plane's senses, fully owned by the owner.

Both follow the same rules:
- the owner approves;
- nothing an LLM writes applies itself;
- discover, don't hard-code;
- never freeze;
- settings live in config;
- security boundaries live in code.

---

## Part A · External app control

### A.1 Four ways to act, safest first

| Way | How (macOS) | Why it ranks here |
|---|---|---|
| **1. App CLI / scripting** | the app's own CLI, `open -a`, `osascript`/JXA (Automation, per app), URL schemes, `shortcuts run` | It uses names, not coordinates, and is the most predictable. |
| **2. Accessibility actions** | the AX API (`AXUIElement`): find an element by role, title or identifier, then `AXPress`, set a value, pick a menu item | It acts on what the control *is*, not where it happens to be, and survives moves and resizes. |
| **3. Keyboard input** | `CGEvent` key events to the frontmost, verified target | Use it when there's no AX action, e.g. shortcuts or typing into a field found by AX. |
| **4. Pointer clicks** | `CGEvent` mouse events at a point, which is the centre of an AX element's frame whenever possible | The last resort. Raw coordinates are only used with a fresh screen check just before the click. |

The planner always picks the highest way that can do the step. A chain records which way it used.

### A.2 Feedback: seeing the result

Every act is followed by an **observe** step, so a chain can verify its post-condition rather than assume it.

- **Process feedback (no new permission):** the collector's existing jobs give running state, CPU, windows and app state (LucyApps), logs, open files and ports. A new `wait_for` step waits on a store condition, bounded.
- **Accessibility tree (Accessibility permission):**
  - the focused app's AX tree, trimmed to depth and size limits from config;
  - read as structured text (role, title, value, enabled, focused);
  - the primary source of what's on screen.
- **Screen capture (Screen Recording permission):**
  - a window or region capture through ScreenCaptureKit;
  - text read locally with Apple's Vision OCR, never sent raw;
  - images aren't stored, only a hash and the masked OCR text, unless the owner pins one;
  - used when AX is missing (canvas apps, games, remote desktops).
- **Narration:** results become grammar statements, e.g. `Safari shows dialog {title: "Save changes?"}`. They are `hypothesis` until a trusted source confirms them (a screen read is an observation, never a collector fact; design 32 `may_act`).

### A.3 Where it lives

- **A new Swift helper, `native/LucyControl.swift`,** compiled on demand like LucySensors and LucyApps. Its argv is fixed in code (a verb plus JSON on stdin): `observe`, `ax-find`, `ax-act`, `key`, `click`, `capture`, `ocr`. It holds no policy; it does exactly one bounded thing per call and reports what happened.
- **Policy lives in Python, `plane/appctl.py`:**
  - target checks;
  - grades;
  - Decisions;
  - masking;
  - the never-touch list;
  - the journal.
- **Catalog tools** (`llm/tools.py`), each graded:

| Tool | Grade | Notes |
|---|---|---|
| `app_observe(app)` | read* | AX tree summary. *Needs Accessibility; its output is masked and fenced as data. |
| `screen_read(app or region)` | heavy | Screen Recording + OCR. Privacy-heavy, so it asks every time unless inside an approved shortcut. |
| `app_cli(app, verb, args)` | command | The app's CLI or `osascript`, handed to the owner in Lazy (23: background code never runs commands), unless it's a step of an approved shortcut. See open question Q2. |
| `app_act(app, element, action)` | heavy | AX press, set or menu. |
| `app_keys(app, keys)` | heavy | |
| `app_click(app, element or point)` | heavy | |

- **Chains (plan 20)** gain `observe`, `wait_for` and `expect` steps. An **approved app shortcut** may run its heavy steps without new prompts, **only** for the app bundle ids and element signatures it was approved with (args-hash, as `approve(id, expect)` does). This is the same model as `chain_run` today.
- **Lucy Control:** a section, *Apps & Automation*, holding:
  - the permissions status;
  - the kill switch;
  - the per-app allow list;
  - approved app shortcuts;
  - a live action log with before/after observations;
  - "what's on screen now" (AX summary).

### A.4 Safety rules (in code)

1. **Off by default:**
   - `appctl.enabled` is false;
   - each macOS permission (Accessibility, Screen Recording, Automation per app) is requested **openly**, after a Decision the owner approves, with a plain explanation;
   - LucyTop never asks for Input Monitoring or Full Disk Access.
2. **Never-touch list, in code, extend-only by config:**
   - password managers;
   - Keychain Access;
   - System Settings' Privacy & Security and Users panes;
   - banking and payment apps (by bundle id patterns);
   - Terminal and other shells (keystrokes into shells would bypass Lazy's command rule; Lazy is the only way to run commands);
   - LucyTop's own confirmation prompts;
   - the macOS authentication dialogs.

   It is never read and never acted on.
3. **Target re-check before every step:**
   - the frontmost app's bundle id and pid;
   - the window title;
   - the AX element's role, title and identifier signature.

   Any mismatch means stop and narrate why. There are no blind retries.
4. **The owner always wins:**
   - real keyboard or mouse input during a run aborts it at once (detected via event timestamps, without Input Monitoring: HID idle time from IOKit);
   - F12 stops it;
   - a visible on-screen indicator (status line ⚙ and a menu bar item while acting) shows it's running.
5. **Bounded:**
   - a rate limit per second;
   - most steps per run;
   - most seconds per run;
   - a typing speed cap.

   All are in config, with code-fixed floors.
6. **Secrets:**
   - typing text that matches the SENSITIVE/secret rules is refused;
   - OCR and AX output are masked before storage or a model;
   - secure text fields (`AXSecureTextField`) are never read.
7. **Everything journaled:** each step has its target, way, args hash, observation before and after, and outcome. The episode timeline shows the whole run.
8. **Voices:**
   - Lucy and Luke get `app_observe` pre-allowed;
   - everything else is heavy (it always asks), or runs inside an owner-approved app shortcut;
   - tasks get only what their grant names.

### A.5 Linux (later, design 27)

The same contract, through AT-SPI (accessibility), `xdotool`/`ydotool` (input) and PipeWire portals (screen capture, which ask the user per session). Wayland limits global input injection, so capabilities are reported per session and the rows hide what isn't possible.

---

## Part B · Full control of collector sources

### B.1 What "complete control" means

Every collector source (job) is a row in Lucy Control. Every one of its settings can be seen there and changed there, live, without restarting anything. Nothing about a source is hard-coded except its security boundary.

### B.2 Sources as config

- **Each source has one file,** `config/data/sources/<job>.yaml`, discovered by the loader (the same rule as the recipes). It holds:
  - `enabled`;
  - `interval` (seconds, or `on_demand`);
  - `scope` (service / interactive);
  - `kind` (state / metric);
  - `history` (full / latest_only / rollup, keep days);
  - `volatile` fields;
  - `timeout`;
  - `priority` (nice);
  - `budget` (most ms per run, most runs per hour);
  - `params` (the source's own options, schema-checked per source: e.g. connections' sample sizes, storage's excluded volumes, apps' scan folders);
  - `visible_in` (tiles/sections that show it).
- **The function** each source runs stays named via `lucy_config.resolve` (today's mechanism). Adding a source written in Python is a code change. **Turning off, re-timing, re-scoping or tuning any source is config only.**
- **The current settings move into these files:** today's `intervals.jobs`, `collector.metric/on_demand/interactive`, `history.latest_only/volatile/rollup` and the per-job knobs. A compatibility shim reads the old keys for one release.

### B.3 The Control "Sources" view

- It's a section, or a sub-view of Running. There's one row per source:
  - state (ok / stale / failing / off);
  - last run;
  - duration (p50/p95);
  - CPU per run;
  - rows written;
  - changes per hour;
  - history size;
  - interval;
  - who's watching (demand).
- **Keys follow the grammar:**
  - `o` on/off;
  - `=` edit a setting (interval, timeout, history…);
  - `e` edit the whole source file;
  - `g` run now;
  - Enter for detail: its latest reading, recent errors, history policy, its tiles;
  - `v`/`u` for versions and restore.
- **Changes apply live:** the collector subscribes to `settings.changed` for `sources.*` and re-schedules that job in place. A bad value is refused with the reason, and the old value keeps running.
- **Cost guard:**
  - lowering an interval below the source's code-fixed floor is refused;
  - a change that raises the estimated CPU above `collector.cpu_budget` asks with ⚠ first.
- **Lucy and Luke** can read every source's settings and stats. Changing them follows 23: `propose()` drafts, or `setting()`, which always asks.

### B.4 What stays in code

- each source's **floor interval** and hard timeouts;
- which binaries a source may run, with their fixed argv (the CHECKS pattern);
- the never-read guard;
- the `private`/masking rules;
- the security lists.

Config can tighten them, never widen them.

---

## C · Open questions for the owner

1. **Scope of first delivery.** A then B, B then A, or B first, since it's smaller and pure control-plane? *Recommendation: B first, then A in two steps (A1: observe plus app CLI/AX; A2: keyboard and clicks).*
2. **App CLI and `osascript`.** 23 says background code never runs commands. Should an **approved app shortcut** be allowed to run its fixed `osascript`/app-CLI steps (args-hashed, per app), or must every one go to Lazy? *Recommendation: allow it only inside an approved shortcut, with exact argv, per app; everything else goes to Lazy.*
3. **Screen capture.** Allowed at all? If so, should a screen read inside an approved shortcut stop asking? *Recommendation: allowed, off by default, asks each time outside shortcuts, and images are never stored.*
4. **The never-touch list.** Are these the right starting entries, and should any apps be added (e.g. Messages, Mail)?
5. **Who may act.** Should Lucy and Luke be able to *propose* app shortcuts (as with `chain_propose`) and run approved ones? *Recommendation: yes, the same as chains today.*
6. **User-defined sources.** Should the owner be able to add a **new** source without code, e.g. "run this read-only command every 5 min and store its output", within the CHECKS-style allowlist? *Recommendation: yes, limited to the allowlisted read-only tools, as a post-B step.*
7. **Linux.** Fold A's Linux path into design 27's plan, or keep it macOS-only first? *Recommendation: macOS first; Linux follows 27.*

## D · Next step

Once the owner has answered C, the coding session writes two one-page plans:
- **40:** sources (B);
- **41:** external control (A1/A2).

They're built after the beta is running and assessed.
