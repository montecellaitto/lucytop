# Options brief: paths from LucyTop to the Universal Meta-Controller (input to critique)

## Decision
Which overall path LucyTop should take toward the end state in `../Universal_Meta_Controller_PRD.md`. The current state is in `../01_LucyTop_Current_State.md`. The output feeds a TRD, and the owner decides.

## Charter (short)
- **Mission:** pick a path and first increments that get LucyTop to PRD M1–M3 (controlled terminal, macOS system slice, intelligence-native with broker), in order to prove the PRD's core claim: native terminal speed plus inspectable, interruptible, model-assisted execution, without losing what works today.
- **Main effort:** the M1 controller core (process registry, event log, action broker, plan revisions, pause/approve). Everything else yields to it.
- **Prohibitions:**
  - Do not rewrite working collectors or views before measuring a need.
  - Do not let any LLM agent execute live changes outside a broker.
  - Do not describe the raw shell or the F3/F4 Claude panes as managed.
  - Do not adopt a dependency, framework or language change without a benchmark.
  - Do not make Linux, GUI or voice a gate for M1–M3.
- **Constraints:**
  - one developer plus coding agents, so human attention is the binding resource
  - Python 3.13, tmux, curses
  - Claude Code 2.1.341 and codex 0.175 both installed
  - no API keys
  - the existing repo has 94 tests

## Candidate paths

**A. Evolve in place (strangler).** Add a small controller core package inside the LucyTop repo:
- an event log and action/plan records in one SQLite store
- a process registry
- a broker that owns dispatch

Lazy Terminal's drafted COMMAND becomes the first brokered action (propose → review/edit → approve → broker runs → result recorded). The LucyTop MCP server (in flight) becomes the broker's tool surface for agents. The dashboard keeps working and later reads shared observations from the core instead of each pane collecting on its own. The existing modules get split along seams as the core needs them.

**B. New controller beside LucyTop.** Start a fresh UMC repo and runtime designed from the PRD contracts (ProcessHandle, ActionProposal, ActionRevision, Event, Observation, ViewSpec). LucyTop is frozen as a collector and view library that the new controller imports or launches. Migrate panes over one at a time.

**C. Replatform.** Rebuild the UI and runtime on a new framework (Textual, or Go/Rust with Ratatui or Bubble Tea) with a daemon plus clients, porting LucyTop collectors. Aimed at NFR performance targets and long-term maintainability.

**D. Agent-host first.** Treat Claude Code (or Codex App Server) as the runtime. LucyTop is an MCP tool server plus hooks. Approvals use the provider's permission system and hooks (PreToolUse etc.). Plans live in the agent conversation. The broker is thin and comes later.

## Cross-cutting axes, decided separately from the path
1. **Provider:** the PRD names Codex first (LLM-01). LucyTop is Claude-based. The options are Claude-first behind a neutral adapter, Codex-first per the PRD, or both from day one.
2. **Platform:** macOS-only through M3 then Linux, or Linux from M1 as the PRD's P0 requires.
3. **UI renderer:** keep curses, or adopt Textual or prompt_toolkit for new surfaces only (plan editor, controller panel).
4. **Process model:** a single controller daemon with tmux panes as clients, versus the current per-pane processes plus shared SQLite.
5. **Storage authority:** SQLite canonical with Markdown/YAML exports, versus files canonical with SQLite as an index.
