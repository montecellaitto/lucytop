# Run record — usability pass and standalone Lazy CLI

Method layer for [06_Usability_and_Lazy_CLI_Plan.md](../06_Usability_and_Lazy_CLI_Plan.md). The deliverable stays free of method vocabulary; this file holds it.

## Sizing

**Chosen:** charter + Black lens + referee.

**Why:** normal stakes, fully reversible (git branch, no merge, no push), but real uncertainty about *where* the clunkiness lives. There was no choice between genuine alternatives that would justify Green/Yellow lenses. The full panel would have cost more than the decision is worth.

## Interrogation (no live answers: flagged defaults)

The user asked to "execute when done planning", so every slot below was defaulted and surfaced rather than asked.

| Slot | Default | Reason | Reversible? |
|---|---|---|---|
| Base branch | New branch from `main`, not from `feature/lucytop-claude-yaml` | Avoid depending on unmerged work. Conflict risk accepted and kept low with surgical edits. | Yes |
| CLI name | `lazy` | Matches the in-shell `lazy` function the user already knows. Nothing on PATH collides. | Yes (symlink) |
| Install | Symlink `~/.local/bin/lazy` | Already on the interactive PATH; one file, removable. | Yes |
| One-shot `lazy ask "…"` mode | Deferred | The agent loop is coupled to a session folder and the zsh buffer; this adds risk for a small gain. | — |
| Paid model calls during testing | None; fake CLI only | Cost and side effects. | — |
| Model flags | Classifier → `haiku`; agent → unchanged unless `LAZY_MODEL` | A one-word classification doesn't need the default model. Answer quality is left as it was. | Yes (env) |

**Blocking slots:** none. Nothing irreversible was in scope. Safety semantics (the approval Enter guard, the checks allowlist, the fail-closed classifier, the tools-disabled flags) were declared out of scope for changes.

## Scope changes during the run (from the user, mid-run)

1. "Issues when it loses context or Claude takes too long" → added tester D (Lazy context and latency).
2. "A better way to distinguish a real command from instructions or help writing a command" → local router (`lazy_route.py`) with run / ask / write / unsure.
3. "Maintain context; the interactive aspect when Claude needs clarification" → context retention on failure, persistence across restarts, reply-mode UX.

## Black lens (critical review of the plan) — findings and disposition

| Finding | Severity | Disposition |
|---|---|---|
| Most likely: the resize hook still hard-coded `lucytop-main`. Test resizes would query the live session and produce false "resize broken" findings. | High | **Confirmed and fixed** before results were used. Tester A was told to restart. Live session was only read, never changed. |
| Most dangerous: an inherited `LUCY_DASHBOARD` could make a standalone `lazy` started inside F5 act on LucyTop's `main` session (feed and header options, kill-pane on exit). | High | **Fixed**: the CLI clears `LUCY_DASHBOARD`/`LUCY_HEADER` and refuses to start inside an existing Lazy shell. |
| Step 4.5 was mostly already done; only `publish()`/`context()` target `main` unguarded. | Medium | Accepted. The residual risk is a user's own tmux session named `main`. Left as is and noted. |
| `~/.local/bin` is on PATH only for interactive zsh. | Low | Accepted. `lazy` is an interactive tool. |
| The zsh `lazy` function shadows the binary inside a Lazy shell. | Medium | **Fixed**: the function forwards `route`, `doctor`, `--version` and `--help` to the CLI. |
| Unknown arguments to `lazy_terminal.py` fall through to the Claude draft path. | Medium | **Avoided**: the CLI never forwards unknown arguments; argparse rejects them. |
| Re-exec must happen before 3.11-only imports. | Medium | **Done**: `lucy_python.ensure()` runs first and is 3.9-safe, guarded against loops. |

## What the method surfaced that an ordinary review would have missed

- **The harness itself was the first defect.** Without the read-back style critique, tester A's resize results would have been wrong, and a "fix" would have been written for a non-bug.
- **Effect vs task:** the old PTY test passed while Lazy's answers were being **erased from the screen** (zle moved the cursor up and cleared the line). Every byte was emitted, so byte-level checks passed. Only looking at the rendered screen in the live run caught it. This is the clearest example on this run of "done right" passing while "the right thing" failed. It is a plausible root of the user's "it loses context" report.
- **The user's own data as an evaluation set:** 69 real typed lines with Claude-classifier labels let the local router be checked against reality before it shipped (agreement on all but 4, each explained).

## Conformance gaps

- **Read-back before dispatch** was done implicitly through structured prompts, not by asking testers to restate. Their scope adherence was good, so the gap had no visible cost.
- **No outside frame reviewer.** Nobody independent asked whether "usability polish" is the right problem versus, for example, merging the YAML/MCP branch first. Noted as a risk in the deliverable.
- **Effect measures** (a week of real use) are pending by construction.

## Rejected along the way

- **Starting round 1 in parallel with classification** (saves about 1.8s): rejected. The local router removes the classifier from about 95% of lines anyway, and parallel starts would add a paid call to every shell command.
- **Streaming output (`stream-json`)**: deferred. It is a protocol change with a larger blast radius than this pass.
- **Treating obvious commands typed in Reply mode as commands**: rejected. A one-word answer such as `docker` to "which runtime?" would run. Instead, Alt-Enter runs a command explicitly, and only `exit`/`logout` bypass.
