# 49 · The conversation model

> **Superseded by 51 / 23 (Dec 14).** Doc 51 (mechanism 7, principle 7) replaces this draft. **Kept:** lines, acts, turns and one stream per writer; no turn order and no duty to answer; Luke's `done:`/`open:`/`recap:`; the librarian filing the owner's unaddressed lines by meaning; `stack_read` of any size. **Changed:** conversations form from meaning, nearness in time and who is in them, split easily and merge only on the owner's or Luke's word (was a threads table with explicit membership); loops are caught by meaning, when new lines stop adding anything (was the `chat.rounds` backstop, now retired, rule 12 and row 3); inner speech never wakes a voice, a spoken line from the other voice does, within Initiative; "since your last turn" is part of the wake packet (51 mechanism 9, was "since you last spoke" plus fixed slots). Read 51 and 47 §5.19 for the current model.

**Status:** SUPERSEDED by 51 (Dec 14); kept as history (was DESIGN, Dec 14). Owner: "game out how this works to be a comprehensive system because you are getting caught in edge cases".
**Replaces:** the piecemeal Dec 14 entries in 23 on turns, refereeing, recaps, parallel threads, the librarian filing, bus threads and Stacks reads. Those rulings stand. This doc is the one model they come from.
**Rule for edge cases:** every case is answered by the rules in §2, never by a special case. If one isn't, the model is wrong, so fix the model.

## 1. Five things, and nothing else

| Thing | What it is | Stored as |
|---|---|---|
| **Line** | something someone said: `{who, text, thread?, kind}`. `kind` is `say` (spoken), `think` (inner speech), `done`, `open` or `recap`. | written to the writer's own stream; published on the bus as `line` |
| **Thread** | a conversation: `{id, topic, members, state open/closed, last_owner_at}` | one row; lines and acts point to it |
| **Act** | something someone did: a tool call, a read, a write, a proposal, a handoff, a recall. It carries `thread?` when done for a conversation. | bus event (as today) |
| **Turn** | one model call of a voice: it reads, then makes 0..n acts and 0..n lines | journal episode (as today) |
| **Stream** | one writer's lines in time order: owner, lucy, luke, librarian | `stream.<who>` (as today) |

**The streams, the chat, the Mind window's Thinking and the bus are all views of the same lines and acts:**
- the chat shows the `say` lines in threads;
- Thinking shows the `think` lines;
- the bus shows everything, and can be filtered by thread.

## 2. The rules

**Speaking**
1. **No turn order.** A voice speaks when it has something to add. A turn may produce zero lines, or several, in several threads.
2. **No duty to answer.** A delivered line never requires a reply. Silence is a normal outcome.
3. **Only its own stream.** Each writer writes only its own stream. The owner's stream is written only by owner doors.

**Waking**

4. **What wakes a voice, and nothing else:**
   - **(a)** an owner line in a thread the voice is a member of, or addressed to it (`@lucy`/`@luke`; an unaddressed owner line wakes both members);
   - **(b)** a voice line in a thread it's a member of, charged to the receiving voice's Initiative budget;
   - **(c)** an Initiative event (a collector change, a strong idea, an owner line to the other voice), within its level and budget.

   A voice's own line never wakes itself. The librarian's lines never wake anyone directly: they reach a voice only as (c).
5. **Busy means queued, never interrupted.** Anything that would wake a voice mid-turn is queued. When the turn ends, everything queued becomes one wake. Owner lines go first and are never charged.
6. **Catch-up:** every turn opens with "since you last spoke". That's a digest of each open thread the voice is in (new lines and acts, a recap when long), plus its stream and the "now" slot, plus a time header. The voice pulls anything more it needs: full threads, Stacks pages of any size, memories.

**Threads**

7. **Opening a thread:**
   - **From the owner:** a line with no thread is filed by the librarian (§2.9), or starts a new thread.
   - **From a voice:** a voice may open one on its own only under (c), within Initiative.
   - The librarian never opens one; it only files lines.
8. **Membership:** the owner, plus every voice that has spoken in the thread or been addressed in it. A member hears the thread; a non-member hears it only through its stream catch-up (all three hear all streams), and it isn't woken by it.
9. **Filing (the librarian):**
   - An owner line with no reply-to and no `@topic` is matched by meaning against the open threads, plus those closed within `chat.reopen_hours`. The best match ≥ `chat.route.min_similar` joins that thread (reopening a closed one); otherwise a new thread starts.
   - The librarian sets only the tag, never the text, and says on the bus where it filed the line.
   - When the librarian is down or slow, a new thread starts.
   - The owner can move a line; nobody else can.
10. **Closing:** Luke closes with `done:` (what was settled) or `open:` (what's left, who has it). The owner can close too. A closed thread wakes no one. A later owner line filed there reopens it.
11. **Recap:** Luke may post `recap:` at any time. Catch-up uses the latest recap instead of the full history once a thread is long (`chat.recap_after` lines).
12. **The loop backstop** (retired by 51: loops are caught by meaning, and `chat.rounds` is gone): within a thread, count the voice-to-voice wakes since the last owner line.
    - At `chat.rounds`, the next wake goes only to Luke, with "close or recap".
    - At `chat.rounds` + 2, the thread is held: it wakes no one until the owner speaks in it, and the owner gets one notice.

**Budget and stops**

13. **Initiative spend:** wakes under 4(b) and 4(c) spend the receiving voice's budget, counted per voice, not per thread. Owner lines never spend.
14. **F12** holds every wake except the owner's own lines to a voice, which still arrive. Nothing is lost: wakes are queued until resume.

**Acts in threads**

15. **Tagging:** an act done in a turn that was woken by a thread carries that thread. A turn woken by several threads tags each act with the thread its line refers to; an act with no clear thread is left untagged.
16. **Reading the Stacks:**
    - `stack_read` for a voice: any page, section, line range or set of pages, with no size cap.
    - Each read is an act (`stack.read`). The librarian counts it as a use (attention, gist days, recall ranking) and never changes the page.
17. **Decisions:** `approve #N` / `reject #N` work in any thread, or none. A Decision isn't owned by a thread, but its card says which thread raised it.

## 3. Gaming it out

Each case names the rules that answer it.

| # | What happens | What the model does | Rules |
|---|---|---|---|
| 1 | Owner: "why is the disk filling?" | The librarian finds no match, so a new thread "disk filling" starts. Both voices wake. Lucy checks and says two lines; Luke says nothing yet. | 7, 9, 4a, 1 |
| 2 | Lucy's second line arrives while Luke is mid-turn | It's queued, and Luke's next turn catches up on both lines at once. | 5, 6 |
| 3 | Luke answers, Lucy answers back, and so on, six times | At `chat.rounds` (4), only Luke wakes, with "close or recap", and he posts `done: cache folder, Lucy cleaned 4 GB`. If he doesn't, at round 6 the thread is held and the owner gets one notice. | 12, 10 |
| 4 | Meanwhile the owner: "also, is the backup running?" | No match with "disk filling", so a second thread starts. Both run at once; closing one leaves the other open. | 9, 10 |
| 5 | Owner, later: "and the logs too?" | It matches "disk filling" (closed 20 min ago, within `reopen_hours`), so the librarian files it there and the thread reopens. Catch-up shows Luke's `done:` line first. | 9, 10, 11 |
| 6 | The librarian files it wrongly | The owner moves the line (one key). The bus shows the move. No voice may move it. | 9 |
| 7 | The librarian is down | Every unthreaded owner line starts a new thread. Nothing hangs or is lost. | 9 |
| 8 | Lucy, with Initiative at level 2, sees memory pressure | Event (c): she opens "memory pressure" with a suggestion, spending her budget. Luke is woken by her line (b), also charged. | 7, 4c, 13 |
| 9 | Budget runs out mid-discussion | Further voice-to-voice wakes are queued, not dropped. The owner's lines still go through. | 13, 5 |
| 10 | F12 during three active threads | No voice-to-voice or Initiative wakes. The owner's own lines still arrive. On resume, each voice gets one catch-up. | 14, 5, 6 |
| 11 | Owner: "approve #12" inside the "backup" thread | The Decision is settled after ⚠, through the owner-chat door. The card noted that the "disk filling" thread raised it. | 17 |
| 12 | Luke reads a 40-page Stacks book in pieces | Each piece is a `stack.read` act tagged with the thread. The librarian bumps attention and counts gist days. The page is unchanged. | 16, 15 |
| 13 | A copied `[initiative]` line pasted into a pane | Its mark fails, so it shows as "You?". It is never the owner's line and wakes nothing. | 3, existing marks |
| 14 | A voice addresses `@lucy` in a thread Lucy hasn't joined | Lucy becomes a member and wakes (charged, if it came from a voice). | 8, 4b |
| 15 | The owner is away for 3 hours with 2 threads open | Voices go quiet once their budgets are spent. On return, Luke may recap each thread; it's not required. | 11, 13 |
| 16 | Both voices speak at the same moment in one thread | Both lines are kept, ordered by bus id. Neither interrupts the other; each sees the other's line at its next catch-up. | 5, 6 |
| 17 | The librarian has a strong idea about the disk | The idea goes in its own stream. It wakes a voice only as an Initiative event (c). The librarian doesn't post in the thread. | 4c, 7 |
| 18 | A thread grows past 60 lines | Catch-up uses Luke's latest recap plus the lines after it. A voice can still pull the full thread. | 11, 6 |

## 4. What's new in code, and what's reused

- **Reused:** streams; bus events; marks and the "You?" fallback; Initiative levels and budgets; recall's `similar`; the Decision door; `chat.rounds` (each as drafted; 51 retires `chat.rounds` and the threads table).
- **New:**
  - a `thread` field on lines and acts, and a threads table;
  - kinds `done`/`open`/`recap`;
  - queued wakes (rule 5);
  - filing (rule 9);
  - the held state (rule 12);
  - the Bus pane's thread filter;
  - `stack_read`'s parts and `stack.read`.
- **Config:** `chat.rounds` 4, `chat.reopen_hours` 2, `chat.route.min_similar` 0.5, `chat.recap_after` 30.

## 5. Tests: one per scenario row
The 18 rows in §3 are the acceptance tests, each named `test_conv_<n>_<short>`. A change to the rules changes the table first.
