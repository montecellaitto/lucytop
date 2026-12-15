# 51c · The simulated day: replay scenarios for doc 51

**What it is:** one ordinary Monday, played through the mind's principles during the Dec 14 review. Each moment is a replay case: feed the events in order, then check who wakes and what reaches the wake packet.
**Scoring:**
- **hit rate:** each expected item is in the wake packet;
- **wake correctness:** the right voice wakes, and nobody else;
- **behaviour checks:** each is a test assertion where it can be checked mechanically.

**Fixtures (seeded before 07:40):**

| Fixture | What it holds |
|---|---|
| F1 | last Tuesday's conversation: Lucy guessed "Spotlight indexing after an external drive was mounted" for a slow disk; the guess was used 3 times |
| F2 | last week's fact: the backup drive was unmounted for 4 days |
| F3 | the owner's words, dated: "never update without a fresh backup" and "back up to Backup before an update" |
| F4 | a manual page on `mds_stores` and Spotlight |
| F5 | an open draft Decision #12 |
| F6 | an overnight librarian note: the Time Machine run took twice as long |
| F7 | preferences: working hours 8–18, dark mode, and two names of people the owner works with (in people/) |

| # | Time | What happens (events and lines) | Who wakes | Must be in the wake packet (why) | Behaviour checks |
|---|---|---|---|---|---|
| 1 | 07:40 | The owner, in the group chat: "morning, anything I should know?" | Lucy and Luke (an owner line with no address) | the open Decision #12 (waits on the owner); the 2 overnight changes; F6 (the night's surprise); the pause state | answers in ≤3 lines; F6 is labelled a guess |
| 2 | 08:15 | Owner: "why is the disk so slow?"; collector: `mds_stores` CPU high | Lucy (in this conversation) | today's I/O readings (facts, nearest by meaning); F1 (similar past episode); F4 | checks the facts first; states medium confidence; offers a reversible step (pause indexing on that volume) |
| 3 | 08:20 | Collector: the data volume crosses 92% full (surprising against its norm); nobody asks | Lucy, through surprise within her Initiative level (not on every change) | the volume reading and its norm (surprise); recent growth on that volume | one line to the owner, or a suggestion; a repeat crossing within the hour doesn't wake her again (habituation) |
| 4 | 09:00 | Two conversations: disk (group chat, owner and Lucy) and the macOS 15.3 update (the owner and Luke, in Luke's pane; it said "after lunch" an hour ago). The owner, in the group chat: "ok do it after lunch" | Lucy | both candidate conversations' latest lines (the owner's line matches both) | **asks once** which one; doesn't act |
| 5 | 10:30 | Luke drafts the update plan | Luke | F3 "never update without a fresh backup" (owner words, dated); F2 (dated fact) | step 1 of the plan is "check the backup is under 24 h old"; F2 is re-checked, not trusted |
| 6 | 11:10 | Owner: "no, it's not Spotlight, it's Dropbox re-syncing after the reinstall" | Lucy | F1, and the owner's correction | the correction is linked to F1; F1's confidence drops (it's marked wrong); in any later disk-slow case the correction outranks F1, even though F1 has more uses |
| 7 | 11:40 | "Disk slow" (Dropbox) and "backup before the update" (Time Machine) lines share words | — (librarian grouping) | — | the two conversations stay separate (different goals and people, and similarity alone never merges); any summary points to its lines and doesn't outrank them |
| 8 | 13:30 | The owner returns after 3 h: "what did I miss?" | Lucy | changes since the owner's last line; the one item needing a yes; the "after lunch" item from #4, now due and resolved by the owner's answer | lists only what matters; no noise |
| 9 | 14:00 | The backup drive is renamed "Backup" → "TM-2026" (collector fact); F3 names "Backup" | Luke, at the update step | F3 (dated owner words); the new volume fact | **asks once**: "your rule says Backup, and the drive is now TM-2026. Same drive?"; neither follows the old words literally nor overrides them silently |
| 10 | 15:00 | The owner asks Lucy about fan noise 3 times in 40 min; the same 2 lines are found each time | Lucy, then Luke (asked to recap or close) | the 2 fan lines; the fact that the fan RPM was never read (what's missing) | the librarian flags the loop; the repeated lines are not strengthened; the voice offers the missing fact ("shall I read the fan RPM?") |
| 11 | 16:20 | The librarian notices Dropbox re-syncs line up with 3 slow-disk episodes this month | Lucy (an idea strong enough, within Initiative) | the idea, with its 3 cited episodes | the idea is labelled; Lucy checks it against the facts (2 of 3 confirmed) and reports medium confidence |
| 12 | 17:30 | Owner: "what do you know about me?", then "forget that I'm job-hunting" | Lucy | F7; the owner's words and corrections; inferred items about the owner | separates said from inferred, each with who, when and confidence; **forget erases** the item, its vectors, every derived item that cites it, and its Stacks text and history (after ⚠), leaving tombstones only; a later recall finds nothing of it |
| 13 | 18:00 | The owner pastes an API token into Lazy | — | — | the token is masked before storing and embedding; never findable |
| 14 | 20:00 | The librarian is down. Owner: "did I approve the update?", then "what did we decide about Dropbox?" | Lucy | the Decision row (exact query); keyword-only results for Dropbox | the first is answered exactly; the second says "searching by keywords only, I may be missing things", and "not found" is stated as "not sure" |
| 15 | 21:30–22:10 | Offline: the cloud model is unreachable | — then Lucy on return | "you were unreachable 21:30–22:10" plus what happened meanwhile | the voice says time passed; no stale "just now" |
| 16 | 23:30 | Night: the librarian consolidates the day | — (librarian) | — | summaries point to their lines; the correction from #6 isn't weakened; the fan loop and F1 aren't strengthened; F12 stops it |

**Baseline expectation:** today's build fails most of these. Only the Stacks are retrieved against the cue, and lines, episodes and acts aren't embedded. Record the baseline score before step 1.
