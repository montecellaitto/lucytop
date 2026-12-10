# Open Questions to Discuss Before the TRD

**Date:** December 10, 2026 · **Status:** Agenda for discussion. Nothing here is decided.
**Reads with:** [01_LucyTop_Current_State.md](01_LucyTop_Current_State.md) · [02_Paths_to_End_State.md](02_Paths_to_End_State.md) · [PRD](Universal_Meta_Controller_PRD.md)

The questions are ordered by how much each answer changes the TRD. For each one: why it matters, the options as currently understood, a starting recommendation where there is one, and what would settle it. The recommendations are starting points for discussion, not decisions.

## A. Decide first: these shape the whole TRD

### A1. Which path from LucyTop to the controller?
- **Why it matters:** it decides whether the TRD describes changes to this repo, a new system beside it, or a rebuild.
- **Options:** see [02_Paths_to_End_State.md](02_Paths_to_End_State.md). In short: evolve in place, a new controller beside LucyTop, a replatform, or agent-host first.
- **Settles it:** agreeing on the recommendation and branches in document 02.

### A2. Which LLM provider comes first, and how neutral is the adapter?
- **Why it matters:** the PRD says Codex first (LLM-01, §5.3 transport direction), but every LLM touchpoint in LucyTop today is Claude Code:
  - the Lazy Terminal classifier and agent
  - the F7 summaries
  - `optimize`
  - the F3/F4 panes and the new MCP server

  Switching is not a flag change. Prompts, output contracts and sandbox flags differ by provider.
- **Options:**
  - (a) Claude first behind a provider-neutral adapter, with Codex second.
  - (b) Codex first, per the PRD.
  - (c) Both from M3, chosen per task.
- **Starting recommendation:** (a). Revisit if Codex App Server's approval and interrupt features prove necessary for the broker.
- **Settles it:**
  - Is the PRD's Codex preference a hard requirement or an assumption?
  - What do the subscription terms allow for automated use?
  - A one-day spike comparing `claude -p` and `codex exec` on structured proposals and tool restriction.

### A3. Is Linux a P0 for the first release?
- **Why it matters:** the PRD marks macOS and Linux as P0 (SYS-01..03). LucyTop's collectors are macOS-only by design (absolute macOS binaries, launchd, unified log). Linux from day one roughly doubles collector, test and sandbox work.
- **Options:**
  - (a) macOS through M3, then a Linux collector layer.
  - (b) Linux in M1. Only the controller core needs to be portable at first; collectors can follow.
- **Starting recommendation:** (a) for collectors, with the controller core written portable from the start (no macOS-only calls in the core).
- **Settles it:** is there a real Linux host and use case in the next three months?

### A4. What exactly is "managed", and what stays unmanaged?
- **Why it matters:** the PRD requires that the raw shell is never presented as brokered (4.2, 7.1). Today the panes are:
  - F3/F4: Claude Code with its own Bash
  - F5: Lazy zsh
  - F3 terminal: zsh

  None is managed. The TRD needs a clear label per pane and per action path.
- **Questions:**
  - Should the F3 Claude ever be allowed to make live changes?
    - If yes, only through broker tools and with its own Bash disabled.
    - If no, it stays a discussion and development pane.
  - Does Lazy Terminal's drafted COMMAND become the first brokered action?
- **Settles it:** a pane and action-path table in the TRD, reviewed together.

### A5. Should the F3 Claude's dashboard tools stay pre-allowed?
- **Why it matters:** the branch being built today lets the F3 Claude use these without asking: focus and zoom panes, send allowlisted dashboard keys, and restart dead dashboard panes. They are UI navigation, not system changes. The worst an allowed key can do is close the F6 or F7 viewer, which is recoverable. But "agent tools that act without approval" is the pattern most likely to be mistaken later for governed execution.
- **Options:**
  - (a) Keep them pre-allowed, documented as navigation only.
  - (b) Require approval for `restart_pane` and `dashboard_key`.
  - (c) Rule: any future system-changing tool must go through a proposal queue, never directly.
- **Starting recommendation:** (a) plus (c).
- **Settles it:** a decision before the branch merges (Phase 0 in 02).

## B. Architecture choices the TRD must state

### B1. Process model
- One small controller process, with tmux panes as clients over a local socket? Or keep one process per pane, coordinating through SQLite?
- **Why it matters:** collection is duplicated across panes today, and it affects pause latency (NFR-05), crash recovery (RUN-07) and the meta-controller panel.
- **Settles it:** measure the current footprint (see B5), then prototype the event log both ways.

### B2. Storage authority
- Is SQLite canonical, with Markdown and YAML as exports? Or files canonical, with SQLite as the index?
- Today there are two SQLite files, `Machine.md`, temporary session folders and tmux options.
- **Why it matters:** the PRD warns against dual-write drift (§6.3).
- **Starting recommendation:**
  - SQLite canonical for runtime, plans, events and observations.
  - Files canonical for human-authored docs and recipes, indexed into SQLite.

### B3. UI technology for new surfaces
- Keep curses for everything, or use Textual or prompt_toolkit only for the new plan editor and controller panel?
- **Why it matters:** the plan editor needs editable fields, focus and forms. That is a lot of custom work in curses.
- **Settles it:** prototype the plan-edit screen in curses and in Textual, then compare effort, keystroke latency and tmux behavior.

### B4. Broker enforcement level for the first release
- What is the honest coverage claim? Brokered argv execution only (the PRD's "managed command")? Or also shell-text actions, with an "unknown effects" label?
- Do we need any OS-level isolation (a VM or `sandbox-exec` alternatives) before M3, or only a disposable fixture folder?
- **Settles it:** the PRD experiments E03 (brokered deletion) and E12 (isolation negative tests) on this Mac.

### B5. Performance baseline and targets
- Do we accept the PRD's proposed NFR numbers? The targets are under 75 MiB, under 1% CPU at idle, and p95 key-to-render under 100 ms.
- **Settles it:** a five-minute measurement of the current layout (panels visible versus hidden), recorded on a declared reference Mac. This is the PRD's M0 gate.

## C. Product and scope questions to brainstorm

1. **What is the first real user task the controller must do end to end?** For example: "find what's holding port 5432, propose stopping it, let me edit, run it, record it." One concrete scenario anchors M1–M3.
2. **How much mouse support stays?** The PRD is keyboard-first, and LucyTop relies on clicks (Program links, status bar). Do we keep both, or require keyboard parity?
3. **How do LucyTop's names map to the PRD's?** Does "LucyTop" become the product name, or the "system observability" module of UMC? It affects repo layout and docs.
4. **Recipes:**
   - Do Lazy's `optimize` recipes become the PRD's Recipe objects (KNO-04, KNO-05)?
   - What is the minimum replayable recipe for M4?
5. **What does "learning" mean in practice for the first release?** Only reviewed and replayed recipes, or automatic discovery of a new CLI (LEARN-02/03)?
6. **Retention and privacy defaults:**
   - What is kept, for how long, and what never leaves the machine?
   - Today's redaction pattern is a start. Does it cover what you consider sensitive at work, for example client names?
7. **Team use:** is this personal tooling, or will colleagues run it? That changes install, config and docs requirements.

## D. Small decisions that can be defaulted unless you object

| Item | Default |
|---|---|
| Language | Stay on Python 3.13 until a measured bottleneck says otherwise |
| Config format | YAML (already being adopted), loaded safely |
| Test framework | Keep unittest/pytest, and add property tests for the plan and approval state machine |
| Decision log | Add `development_docs/decisions/` with one short record per decision (ADR style) |
| Branching | Risky work in worktrees, as for the YAML and F3 change |

## E. What would change these questions

Raise immediately if any of these turn out true. Each would reorder the list above.
- Subscription terms or the CLI's features don't allow automated, tool-restricted use for the chosen provider.
- The F3/F4 Claude panes can't have their own shell disabled while keeping MCP tools.
- Linux becomes a near-term requirement.
- The footprint measurement is far over the targets. Then the process model (B1) becomes urgent.
