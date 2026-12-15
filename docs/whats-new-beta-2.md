# What's new in Beta 2, and what to try

Beta 2 has four big themes:
- You can read Lucy's mind and talk back to her.
- She and Luke have a library of their own and can act on their own a little.
- LucyTop tunes itself in small, explained steps.
- Many smaller fixes from your Beta 1 notes.

Everything below works from Home (F2), Lucy Control (F8) and the new Mind window (F10).

## Getting it

In your LucyTop folder, run `git pull`, then `lucytop --upgrade`, then quit LucyTop's panes and start `lucytop` again.

- Your data, memories and settings stay as they are.
- The collector restarts by itself.
- Your layout is tidied up in place: Luke's pane is now called "Luke · plans", and old helper panes close.
- The upgrade also adds a starter page about you (`people/owner`) and a short book about how Lucy's mind works. It never writes over anything you've edited.

## What's new

**The Mind window (F10).** One screen shows what Lucy and Luke are thinking about:
- **Attention**: what each one holds in mind, and why.
- **Thinking**: their conversation with each other and with the librarian.
- **Happening**: what the machine and the voices just did, in plain sentences.

`T` turns the detail up or down (Calm, Normal, Everything), and `m` draws the attention graph.

**Talk to both of them at once.** The "Say to everyone ›" line at the bottom of the Mind window (or `>`) sends your words to Lucy and Luke together.
- Start a line with `@lucy` or `@luke` to talk to one.
- When they disagree, they work it out. They speak only when they have something to add. If they run out of lines for the day, the conversation ends with both views and Luke closes it.
- Their back-and-forth counts as speaking up on their own, so it uses their Initiative budget (below): at Quiet, or once the hour's budget is spent, they wait. Your own lines never wait.
- You settle it with `go`.
- `approve #12` there shows the same ⚠ card as Lucy Control.

**Conversations sort themselves.** Each line you say joins the conversation it's about, by meaning, not just the latest one. A new topic starts a new conversation, and it reaches both voices; a line in an ongoing one reaches the voices in it. If it isn't clear which conversation you meant, the voice asks you once. Filed wrong? Select your line in Thinking and press `J`.

**A hint when they go in circles.** If a conversation's last three exchanges add nothing new and the replies sound alike, Luke is asked once whether it's getting anywhere. It's a hint only: nothing closes unless he says so.

**Steer what she thinks about.** Select a line in the Mind window and press:
- `f` to focus on it, `+` to keep it in mind, `-` to let it go;
- `C` or `W` to confirm an idea or call it wrong;
- `S` to stop showing that kind of thing.

Nothing is deleted; she just weighs it differently.

**Forget means gone.** When you forget something, it's erased everywhere: the memory, its history, its search entries, and everything made from it. You always see a ⚠ list of what it takes first.
- In Lazy: `forget <id>`, then `forget <id> yes`.
- On the Mind window's line: `forget <what>`.
- In F8 → Knowledge: `F` on an automatic memory.
- A Stacks page or passage: `lucytop --stacks erase PATH`.

When Lucy or Luke forget something, it's only put away (archived). If you ask them to forget something everywhere, they file a Decision for you.

**Memories know how sure they are.** Each memory now has two numbers: how easily it comes to mind (use spread over days keeps it longer) and how sure LucyTop is of it (only evidence or your word raises that). When you approve a memory, it becomes as sure as your own words.

**Each turn starts with what matters.** When Lucy or Luke wake up they're told:
- who or what woke them;
- what waits on you;
- whether F12 has paused things;
- your standing rules, in your own words and dated;
- the few things closest in meaning, each with why it's there.

If the librarian was down or Claude was unreachable, they're told only what was recorded.

**They wake for surprises, not routine.** LucyTop learns each reading's usual level and its weekly rhythm, and wakes a voice only for something unusual, said in plain words. A trend is watched quietly. A disk that will be full within a week wakes them once.

**Habits.** When you approve the same fix for the same kind of surprise three times and it works each time, the librarian offers it as a habit. Approved, it runs by itself next time, instead of waking a voice. It runs only its exact steps, asks you for anything irreversible, and is withdrawn if it ever goes wrong. An offer waits 14 days for you.

**Ideas on the fly.** The librarian (the third voice) offers "💡" ideas when something surprising happens. They are guesses until you confirm them, and they never act on their own.

**The Stacks (F8, then 9).** A library of plain Markdown pages that Lucy and Luke keep outside their minds: projects, people, ideas, references and your instructions.
- Every change is saved as a version, and you can undo any one of them (`r`).
- Only you can write `instructions/`.
- Lucy and Luke can read `people/` (your ruling) and use it to learn what you like. Passwords and keys are masked there, as everywhere.
- Each of them keeps notes in `models/` on how you like to work with them, and on each other. Every note is a guess, never an order, and your own words always win. F8 → Knowledge, the Signals row's "models" number, shows how often those guesses turn out wrong.

**Initiative.** Lucy and Luke can now notice things and speak up without being asked. Each one has a level:
- 0 Quiet
- 1 Notice
- 2 Suggest (the default)
- 3 Act light

Change it in F8 → Running → Initiative, or with `lucytop --initiative set lucy 1`. They never act on a timer, never while F12 has paused things, and only within small hourly budgets.

**Self-tuning, explained.** LucyTop may now adjust a few of its own memory and attention settings, one small step at a time, and only when a replay of past data shows the step helps. Each change:
- is said in one plain sentence in the librarian's stream and in the Stacks page `journals/librarian.md`;
- shows in F8 → Knowledge → Self-modification;
- can be undone with `lucytop --selfmod revert <name> <version>`.

`lucytop --selfmod freeze` stops self-tuning.

**Honest when the AI is offline.** When Claude is signed out or unreachable:
- the Mind window shows "AI offline — Lucy and Luke can't think right now; LucyTop still watches";
- Home's header says "AI offline", and the status line says "Lucy: offline";
- background work waits, trying again after 1, 2, 4… minutes instead of every few seconds;
- signing in ends the wait at once.

**Easier everywhere.**
- One key grammar: `!` runs the selected row's action, and `g`/`G` and PgUp/PgDn move the same way in every view.
- `w` pops a view out into its own window.
- Smooth scrolling with the wheel or trackpad.
- Plainer Decisions, Settings and labels.
- Start, stop and restart services from the Users & services view or F8 → Running, always behind a ⚠ y/n.
- `q` from Home detaches this terminal and leaves everything running.

**A daily health check.** `lucytop --audit` reads everything and says PASS or FAIL. It checks three things:
- every change LucyTop made to itself was decided by you, or is one of the listed exceptions;
- nothing froze;
- the databases are sound.

`lucytop --tokens` shows how many AI tokens each part used per day. F8 → Knowledge's **Getting smarter** row shows whether LucyTop predicts your machine better over time, how many surprises it handled without a voice, how often a wake led nowhere, and how many proposals you accepted.

What keeps your three doors shut, and what is left to your judgement, is on one page: [Security in Beta 2](security-beta-2.md).

## Known limits

- LucyTop doesn't know which app is in front or whether you're at your Mac. A long game or another heavy app may wake Lucy once.
- An overnight macOS update may wake Lucy once.

## What to try first

1. **Open F10 and ask yourself, "what is Lucy thinking about, and why?"** If you can't answer it in one look, tell us what got in the way.
2. **Say something to both voices** from the Mind window's bottom line, for example "what's using the most disk, and should I clean it?" Watch them answer and agree.
3. **Steer once.** Select a line in Attention and press `f`, then `-` on something you don't care about. See whether her next answer follows.
4. **Put a page in the Stacks.** Tell Lucy "put that in the stacks", then open F8 → 9, read the page, edit it, and undo the edit with `r`.
5. **Set Initiative.** Try Lucy at 1 (Notice) for a day, then 2 (Suggest), and tell us which one felt right.
6. **Sign Claude out for a minute** and check that the views say "AI offline" and stop retrying. Sign back in and they pick up again.
7. **Forget something once.** In Lazy, `forget <id>` on a memory you don't want: read the ⚠ list, then confirm, and check `lucytop --recall` no longer finds it.
8. **Run `lucytop --audit` each morning** during the soak. It should say `clean`. If it doesn't, the FAIL line says what to look at.

## Tell us

For each thing you open outside LucyTop, tell us what it was and why. Tag each note as a **bug** (something broke) or a **want** (something you wish it did). Those notes decide what comes next.
