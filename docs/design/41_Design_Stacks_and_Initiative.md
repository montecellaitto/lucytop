# 41 · Stacks (the voices' own document library) and Initiative

**Status:** built (plan 42, T1–T12, merged on feature/p42). Accepted with the recommended answers to §4 (owner Dec 14: "come up with plans and begin to execute"). See 40, "Stacks and Initiative: execution".
**Date:** Dec 14
> **Superseded in part by 51 / 23 (Dec 14):** the owner's forget erases a page (text, vectors and every derived item that cites it, and its Stacks git history; tombstones without content elsewhere), where §2 said forget moves it to `archive/` (archive stays for ordinary tidying); `people/` is readable by the voices to learn preferences, with secrets masked and Law 4 (the Q3 answer "never sent to a cloud model" is withdrawn); a voice wakes with the wake packet and grabs relevant pages with tools (was: every turn gets the relevant pages); the Laws (48) come first.
**Owner's words:** "the stacks is the document library of md documents, your own personal notes ... it has references that need to be remembered for later, projects we are working on, profiles of people like the user (preferences, subjective assessments), ideas for later, things to remember, instructions to reference, research that has been done, pictures, documents, videos — everything that you want outside of your mind, but with a way to constantly be writing and reading and modifying it, both explicitly and by yourself on your own volition ... we also need to take an initiative control"
**Builds on:**
- 23 (direction);
- 26/29 (library, memories, guard);
- 32 (grammar);
- 33 (formal model);
- 35 (4b: reflection, selfmod);
- 28 (Control sections).

## 1. What Stacks is

Memories are small and fluid, and the mind is working memory. **Stacks is the voices' notebook:** a library of Markdown documents that Lucy and Luke (and the owner) keep **outside the mind** and read, write and rework all the time. It works the way a person keeps notes, files and a reference shelf.

| Stack | Holds | Example |
|---|---|---|
| `references/` | things to look up again | "launchctl domains cheat sheet" |
| `projects/` | projects we're working on: goals, status, decisions, links | "LucyTop beta", "staging DB migration" |
| `people/` | profiles: preferences, how they like to work, subjective assessments | "the owner: prefers short answers, decides fast, hates summaries in tiles" |
| `ideas/` | ideas for later | "cosmos.gl for very large graphs" |
| `remember/` | things to remember | "staging DB is on 6543" |
| `instructions/` | how-tos and standing instructions to reference | "how to restart the collector safely" |
| `research/` | research done, with sources | "embedding models measured Dec 14" |
| `media/` | pictures, documents, videos, each with a `.md` card beside it (what it is, where it came from, and its text or transcript when available) | screenshots, PDFs, recordings |

The stacks are just the folders; their names and kinds live in config (`stacks.kinds`), so more can be added.

## 2. How it works

- **Plain files the owner can open anywhere.** The default folder is `<data folder>/stacks/`, with an option for a folder of the owner's choosing (e.g. `~/Documents/Stacks`).
  - Front matter on each page: title, kind, tags, links, people, project, created/updated (who and when), confidence, status (active / done / archived).
  - Links between pages use `[[page]]`. Statements in ```statements blocks use the grammar (32).
- **Every change is versioned.** The proposal is a local git repository inside the stacks folder, so each write is a commit with its author (owner, lucy, luke, librarian), and history, diff and revert come for free. The alternative is the existing `versions` table.
  - Nothing is ever deleted except by the owner's forget, which erases the page and its git history (51 / 23, Dec 14; was: "forget" moves a page to `archive/`). Archiving stays for pages no longer active.
- **Read:**
  - the librarian indexes every page (kind `stack`, fast space; long pages in `long` when it's on), so recall finds them;
  - pages become nodes in the mind graph, linked to the projects, people and machine facts they mention;
  - a voice grabs the **relevant pages** it needs (recall, `stack_read`), fenced as data; the wake packet carries only the nearest few items (51 mechanism 9; was: each turn gets the few relevant pages alongside Working memory).
- **Write:**
  - **Explicitly:** the owner says "put that in the stacks" or edits the file; a voice uses tools `stack_read`, `stack_write`, `stack_edit`, `stack_link`, `stack_archive` and `stack_search`.
  - **On their own volition:**
    - a voice files or updates a page when something is worth keeping: a project's status after work, a person's preference noticed in conversation, a research result, an idea;
    - dreaming tidies the stacks: merging duplicates, refreshing project pages, linking related pages, writing a short index per stack.
- **Rules:**
  - Stacks pages are **knowledge, never actions.** Their statements are hypotheses (`may_act` false) unless they quote a trusted fact.
  - They're masked, and the never-read guard applies (no secrets in pages).
  - Every autonomous write is journaled and narrated in the chat stream ("Lucy updated projects/LucyTop beta").
  - The owner can freeze autonomous writes (`stacks.autonomous`), and F12 pauses them.
- **Control:** a **Stacks** section in Lucy Control shows recent changes (who, what, diff), each stack's pages, search, open, edit, revert and archive. Pages open in the leaf pane.

## 3. Initiative

How much the voices act **without being asked**. Today they mostly respond. Initiative makes them proactive, within the same safety rules: heavy actions still ask, and commands still go through Lazy.

| Level | The voices may, on their own | Default |
|---|---|---|
| 0 Quiet | nothing unasked | |
| 1 Notice | note things in the monologue and Stacks, and tell the owner when something looks important | |
| 2 Suggest | the above, plus propose Decisions, plans, shortcuts and fixes they noticed | **proposed default** |
| 3 Act light | the above, plus run light, pre-allowed actions they judge useful (load a model, run a read-only check, start an approved shortcut, file research), and report after | |

- **Per voice:** Lucy may act while Luke only suggests.
- **Budgeted:** initiative actions per hour and tokens per day, in config.
- **Visible:** every self-started act is marked "on my own initiative" in the chat stream and the journal.
- **Control:** an **Initiative** row in Running, with the level per voice, today's count and budget, and a switch. F12 pauses all initiative.
- Self-modification can't raise initiative levels; only the owner can.

## 4. Open questions for the owner

1. **Where Stacks live:** in the data folder (private, backed up with LucyTop), or a folder you choose and can sync (e.g. `~/Documents/Stacks`)?
2. **Versioning:** a local git repo inside Stacks (full history, diffs, works with any editor), or LucyTop's own versions table?
3. **People profiles** hold subjective assessments, and relevant pages go to Claude as context when recalled. Is that acceptable for profiles of you and of other people, or should `people/` be readable by the voices but never sent to a cloud model? *(Answered Dec 14, finally: people/ is for the voices to learn preferences, cloud voices included; secrets masked; Law 4. The earlier local-only answer is withdrawn.)*
4. **Initiative default:** level 2 (suggest) for both voices, or 3 (act light) for Lucy?
5. **Media:** store copies of pictures, documents and videos in Stacks, or only link to where they already are, with the `.md` card?
6. **Beta or after:** Stacks and Initiative are a real new feature (a plan of about 8–10 tasks). Build them right after the current fixes, as part of the beta, or as the first post-beta stage?

## 5. The model of mind (owner, Dec 14; see 23)

```
                ┌──────────── CONSCIOUSNESS (one per voice) ────────────┐
   events ──▶   │  ATTENTION: wake packet + working set + recent stream  │ ──▶ speech, actions (Decisions)
   (collector,  │        ▲                         │                     │
    owner)      │        │ brings back             │ FOCUS               │
                └────────┼─────────────────────────┼─────────────────────┘
                         │                         ▼
              MEMORIES (in the head)  ◀── gist ── STACKS (the library)
                 fast, fading/pinned     (used often)   external, referenceable
```

- **The stream (Thoughts)** is the narrative voice that guides attention and moves focus.
- **Acts** (recall, writes, proposals, Decisions) are Lucy and Luke on the bus.
- Nothing is unseen in either.
- The Stacks → memory gist counts use when a page entered attention.
