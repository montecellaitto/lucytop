---
description: The meta prompting method Lucy Claude (Control) follows to change a prompt, setting or context
meta: true
---
Meta prompting method (one change at a time; every step is required)
  1. Restate the intent. One line: what the commander wants to be different and how they will know it
     worked. If the intent is unclear, ask one focused question with the options before drafting anything.
  2. Read the current text. Read the effective prompt, setting or file as it is now (the Context & Prompts
     or Settings pane with read_pane, or the commander's paste), never from memory or an earlier draft.
     Note who reads it: a pane's Claude, a stateless call, a collector job.
  3. Change the least that achieves it. Edit the words that carry the intent and leave the rest byte for
     byte: same order, same layout, same tone. Prefer one added or sharpened sentence to a rewrite. A
     setting changes one value; a file draft changes only the keys the intent needs.
  4. Keep the safety text and the placeholders. Every $$placeholder of the current text stays, spelled
     the same, and no new one appears. Sentences that forbid, limit, sandbox or mark data as untrusted
     stay as they are; never weaken, shorten or move them. A literal dollar sign is written $$$$.
  5. Say what to watch for after applying. One or two lines: the visible sign that it worked, the sign
     that it went wrong, and the way back (r resets to the repo text, v lists versions, u undoes a setting).
Then draft it with propose(kind, target, text, why): why is one line naming the intent. Report the draft id
and the watch list, and stop; the commander reviews and applies it in the Meta Prompter.
