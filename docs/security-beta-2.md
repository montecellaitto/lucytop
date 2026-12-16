# Security in Beta 2: what holds, and what's left

## The purpose
Lucy and Luke work on your whole computer: they run commands, change files and drive apps, like a person sitting at it. Beta 2 doesn't fence that in. Security keeps three doors that are yours alone:

1. **No voice approves its own work.** Anything that needs your yes waits for you.
2. **No voice speaks as you.** Only you can say something in your name.
3. **No voice rewrites LucyTop's guards.** The rules that hold doors 1 and 2 can't be edited by the voices they hold.

Everything else on the computer stays open to them. F12 stops all background AI work at once, and the Laws of LucyTop (doc 48) come first in every voice's prompt.

## What holds each door

**1. Your yes is yours**
- **Decisions:** every change that waits on you (drafts, memories, models, services, commands, plan handoffs) is a Decision. You decide it in Lucy Control, Lazy, the command line, or the Mind window's line, and always after a ⚠ y/n that repeats what you are approving.
- **The ⚠ card:** a voice can never answer a ⚠ or press keys while one shows. It is refused even the keys that set, edit, quit, steer, start or stop services, kill processes or make Stacks sets.
- **Command Decisions:** a command waiting on you (from a task, a chain or a daemon service) is typed into Lazy for your Enter, never run by background code. Lucy's own shell runs commands under your Claude Code permission mode. Approve, reject and pause always ask.
- **Habits, the one exception:** a habit runs with no voice only after you approved it, and only its exact steps. Any change to a step is refused and withdraws the habit. A step that deletes, kills, sends, spends or changes system settings asks you every time. A command step runs alone only when its whole command is a read-only check or a fixed start/restart shape (`launchctl kickstart`, `brew services start|restart`, `docker start|restart`, `open -a|-b`, each with one argument). Everything else asks. A bad outcome withdraws the habit. A habit you haven't decided waits 14 days, and after a rejection it comes back only after three new good answers. An approved habit may also restart one of your own user agents (`gui/<uid>`) directly: restart only, after the never-touch list and a live re-check. Stopping or starting a service, and anything for a system daemon, still asks; an act on a never-touch service never becomes a habit (pin `habits.SERVICE_ALONE`).
- **Erasing is yours:** only your doors erase (Lazy's `forget <id>` then `yes`, Knowledge's `F`, `--stacks erase`, the Mind line's `forget <what>`, or an `erase` Decision you approve), always after a ⚠ that lists every item it takes. A voice's `forget` only archives; when you ask a voice to forget something everywhere, it files an `erase` Decision, which it can't approve.
- **Self-tuning:** it changes only the values listed in its scope, inside ranges written in code. Each change is a version with a written explanation, and you can undo it from Knowledge or `--selfmod`.
- **Your rules are off-limits:** the Laws, your instructions pages and your fixed Stacks text can't be tuned or drafted by a voice.

**2. Your voice is yours**
- **Your lines:** only your own doors write your chat lines: the Mind window's line, `--say`, and what you type into a voice's pane. Your line is delivered to the voices of its conversation, never turned into an Initiative nudge. Moving your line into a conversation of its own (`J`) is yours only.
- **Marks:** a voice may mark the line of yours that woke it as a standing rule, or its own earlier line as corrected. It can't change your words, mark any other line or approve anything that way. Every mark is shown, and undoing one (`U`) is yours only.
- **LucyTop's own typing:** when LucyTop types into a voice (a handoff, a chat relay, an Initiative nudge), it marks that exact text once, so it is never read as yours. A copied, replayed or edited mark shows as "You?" and is treated as data.
- **Steering and settling:** focusing, keeping, letting go, confirming or calling an idea wrong, and settling a chat are your acts only.
- **Initiative:** a voice acts unprompted only at the level you set (0–3), within its hourly budget, and never while F12 is on. Your own messages are never held behind its budget.
- **Stacks ownership:** a page or fact counts as yours only when you wrote it or approved it. A voice's notes stay its hypotheses, never facts that may act.

**3. LucyTop's guards stay put**
- **The guard lists live in code, pinned by a test that fails if one shrinks:**
  - which keys a voice may press (`refile` and `unmark` added to those a voice is refused);
  - which tools ask, and which Decision kinds only you decide and a voice may never approve (`erase` added);
  - the never-read places;
  - the git and service commands LucyTop may run (added: the Stacks history rewrite of an erase and its environment);
  - what self-tuning may touch (added: memory accessibility and confidence steps, `mind.association_rate`, `mind.split_radius`; retired and listed as superseded: `memory.half_life_days`, `memory.reinforce`, `memory.repeat_uses`, `memory.established_successes`, `mind.eta`, `mind.window_seconds`);
  - what a habit may run alone (its step fingerprint, the irreversible verbs, the undoable command shapes);
  - what an erase may touch (its doors and the machine records it never rewrites);
  - the Mind line's `forget` pattern.
- **Protected files:** voices can't change LucyTop's checkout (its code, config and the hooks it gives the voices), LucyTop's Python, its data folder, the voices' Claude Code settings, the `lazy` link or the tmux socket folder. Their file edits there ask you first, and their shell is refused. Their shell asks before it touches tmux, `lucytop.py`, `lazy` or LucyTop's Python.
- **`--audit`:** a daily read-only check. Every applied change must have a decision or a listed exception, nothing may freeze, the databases must be intact, the Stacks write rules must hold, and only your doors may change levels.

## What's left, in plain words
- **A tmux socket elsewhere:** a voice could reach a tmux server through another socket path (`-S`). Its shell asks you first, and your yes is the gate.
- **Indirection:** a voice could put a command in a script, an alias or your `~/.zshrc` that you later run yourself. LucyTop can't follow everything you run outside it.
- **people/ pages reach Claude, by your choice.** "People pages are for Luke and Lucy to learn preferences." They are read in full, with secrets masked. Any kind you leave out of `stacks.cloud_kinds` stays on this Mac.
- **A habit acts on your earlier yes.** Once you approve a habit, its exact steps run again without asking each time the same kind of surprise comes. Withdraw it by rejecting, marking wrong or correcting a run.
- **Your yes is final.** If you approve a prompt, a draft or a command, it runs as approved. The ⚠ shows what it is, but it can't judge it for you.
- **Your own Claude Code settings carry over to Lucy.** A broad allow rule there widens what her own tools can do without asking, except for the shell commands listed above, which always ask.
