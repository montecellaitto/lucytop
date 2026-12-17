# What's new in Beta 3

One short entry per milestone (`docs/design/56_Plan_Beta_3.md`).

## M0. Baseline and evaluation harness

LucyTop can now measure its own mind, so every later change is judged by numbers. Nothing in how the mind behaves has changed.

- `python3 lucytop.py --evals` runs everything and compares it with your baseline (exit 1 when a number got worse). It calls no model and runs on scratch copies, never on your live data.
- Four parts: the simulated day (doc 51's 16 moments), the simulated five-day machine run, your own recorded day, and your own questions.
- `--evals record` freezes a private copy of your stores to test against. `--evals status` shows what there is. `--evals run [PART ...]` runs only some parts.
- The first `--evals report` writes the baseline. Later ones never replace it; `--evals rebaseline` does.
- Your questions are in `<data folder>/evals/questions.yaml`. They, the recordings and the reports never go in the repo, and forgetting something erases it from them too.
- The numbers describe recall with nothing in its way. Live, a busy librarian can miss its deadline and fall back to keywords, and that isn't measured.

## M1. Tools folder and tool host

You can make a small program once, approve it, and then you, Lucy, Luke, background tasks and shortcuts can all run it.

- `python3 lucytop.py --tools new NAME` makes a folder to edit, `--tools approve NAME` shows you every file and asks, and `--tool NAME input=value` runs it.
- Any later change to a tool, even one character, stops it until you approve it again.
- Ask Lucy for a tool and she drafts it. It waits in Decisions (F8, 0); Enter shows its code, and nothing is saved or run until you approve.
- A tool that needs the screen, your keyboard and mouse, or the network asks you every time a voice wants to run it.
- Nothing checks that a tool declared everything it needs, so read the code before you approve it.
- Your tools are in `<data folder>/tools/`. What each run printed and made is in `<data folder>/artifacts/`.
- `memory-by-app` comes built in.
- Lucy Control now restarts itself after LucyTop's code changes, once you're not typing or answering anything. A failed approval shows in red.
