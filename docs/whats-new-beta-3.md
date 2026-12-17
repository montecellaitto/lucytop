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
