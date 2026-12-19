# The message protocol

Every part of LucyTop talks on one **machine bus**. This is the exact protocol: what a message looks like, what each kind means, who may send it, and how to read or write one. The reference at the end is made from the code's own registry, and a test fails when this page and the code disagree.

Where things are: the kinds in `config/data/message_kinds.yaml`, the shapes in `config/data/schemas/messages/`, the rules in `src/lucytop/storage/message.py`, the log in `src/lucytop/storage/log.py`.

## Reading the bus

| Command | Shows |
|---|---|
| `python3 lucytop.py --bus tail` | Messages as they come, those that are kept. Ctrl-C ends it |
| `--bus tail '*'` | The live ones too (readings, model calls, the journal) |
| `--bus tail say response 'tool.*'` | Only those kinds or topics |
| `--bus tail --conversation 812` | One conversation: so far, then as it goes on |
| `--bus trail 41` | What led to message 41, and everything it caused |
| `--bus log [KIND]` | The last 20 kept |
| `--bus status` | Whether the bus is up, how many messages are kept, and how many have no recorded cause |

A line reads: number, time, kind (and its topic when that is a different name), from → to, `← #` what led to it, `[conversation]`, and what it says.

```
#41 15:02:11 say (stream.owner) owner:mind → all [812]  what is filling the disk?
▸ #44 15:02:12 deliver session:host → session:lucy ← #41 [812]  what is filling the disk?
  └ #45 15:02:13 tool.call session:lucy → tools ← #44 [812]  recall(query=disk)
    └ #46 15:02:13 tool.result tools:recall → session:lucy ← #45 [812]  recall ok in 41 ms: 5 found
  └ #49 15:02:20 response session:lucy → session:host ← #44 [812]  Caches: 40 GB of them.
```

## The envelope

| Field | Means |
|---|---|
| `id` | The log's own number: in order, never used twice. A live message has none |
| `at` | When, in seconds since 1970 |
| `kind` | What sort of message it is (the reference below) |
| `topic` | The name code publishes and listens by; the kind's own when there is no other |
| `src` | From, as `component:function`: `session:lucy`, `librarian:surprise`, `owner:control` |
| `dst` | To: a component, or `all` |
| `cause` | The number of the message that led to this one |
| `conversation` | The thread it belongs to. Yours have a number; work the machine started has `m` and the number of its first message |
| `item` | What it is about: `action:12`, `draft:3` |
| `rev`, `prev` | A later answer to the same ask: which revision, and the one it replaces |
| `local_only` | 1: it holds something kept local, and never goes to a cloud engine |
| `intent`, `loop`, `confidence` | What kind of line you typed (M5), the loop it belongs to (M3), how sure it is |
| `outbox` | The store row it came from |
| `body` | What it says, in its kind's own shape |

## The rules

1. **A chain of causes always ends at you or the world.** Only these may have no cause: a message from one of your doors, and the kinds marked "may start a chain". A cause is always an older message.
2. **Your kinds come only from your doors.** `say`, `decide`, `forget`, `pause`, `initiative`, `laws`, `grant`, `act`, `steer`, `idea.pin` and `pad.input` are refused from anyone else, in code. The doors are `control`, `cli`, `lazy`, `owner-chat`, `lucy-prompt`, `mind`, `pane` and `install`.
3. **Two lanes.** A durable message is on disk before the code that sent it goes on, and is kept until you forget it. A live one is delivered and dropped.
4. **Refused, never cut.** A durable message over `bus.message_bytes` is refused whole. A tool's long result is recorded by its size and hash instead.
5. **One answer for each ask.** The kinds that want a `response` get one, whose `cause` is the ask. A later answer is its next revision.
6. **Your words travel unchanged.** A `deliver` of your line holds exactly what you said; what LucyTop put around it is in `note`.
7. **Kept local stays local.** A model call carrying such text to a cloud engine is refused, and its `llm.call` says so.
8. **Ideas are not free text.** No kind in the mind family has an open text field.

Passwords and other sensitive text are masked or held back before a message is written. A held-back tool result records only its size, and so do the results of Claude Code's own tools (a file it read, a command it ran).

**When a cause isn't known,** the message is kept all the same: it hangs from an `observe` that says "cause not recorded", and `--bus status` counts those. Nothing is guessed. Messages from before Beta 3 M2 have no cause and aren't counted.

## How it flows

**You say something.** The line is a `say`. Each voice it goes to gets a `deliver` with your words. The voice's tool calls answer that `deliver`, whatever a tool does answers its `tool.call`, and the reply is the `response`. A line typed straight into a voice's pane needs no `deliver`; the reply answers your `say`. Until Mike arrives (M5) each voice gives its own answer.

**One voice hears the other.** Lucy's `response` reaches Luke as a `deliver` whose `of` is `response`. A plan he hands over is a `handoff`, and what came of it is the `response` to that.

**The machine starts it.** Something surprising is an `observe`. If it is worth a voice's time, a `wake` follows, and that voice's turn answers the `wake`.

**Something needs your yes.** The request is an `action.proposed`, your answer a `decide` pointing at it, and what it then does points at your `decide`.

**Something is looked up.** A `recall.query`, then `recall.decided` (which way of looking answered, and how long it took), then a `response` listing what was found by name, never a copy of the text. They are written just after the answer, so recall is no slower. A search made so that you can forget something is never written.

**A background run** answers whatever it was queued for, however much later it runs.

**You forget something.** Every message holding it is deleted, or emptied when it records an act, so a chain through it still holds.

## Sending a message

Publish by topic, inside the transaction of the act it tells of. The cause comes from the work going on, so most code says nothing about it.

```python
import lucytop.plane.store as lucy_store
import lucytop.storage.message as lucy_message

with lucy_store.connect() as db:
    line = lucy_store.publish(db, "stream.owner", "owner", {"text": "tidy the notes"}, src=lucy_message.door("cli"))
    with lucy_message.work(line):                       # everything published in here answers the line
        lucy_store.publish(db, "stack.write", "lucy", {"by": "Lucy"})
    with lucy_message.work(why="the machine was idle"):  # its own clock started it: said once, as an observe, when needed
        lucy_store.publish(db, "stack.write", "librarian", {"by": "Librarian"})
```

`publish()` also takes `cause`, `src`, `dst`, `conversation`, `item`, `local_only` and the rest of the envelope. Other ways to carry the cause:

| Use | When |
|---|---|
| `lucy_message.because("why")` | Decorates a function that its own clock starts |
| `lucy_message.carried(fn)` | Runs `fn` on another thread with the same cause |
| `lucy_message.about(db, "action:12")` | The newest message about an item, as a cause |
| `lucy_turns.called(name, args, run, src=…)` | Runs a tool with its `tool.call` and `tool.result` |

## Listening

```python
import lucytop.plane.store as lucy_store
import lucytop.storage.bus as lucy_bus

with lucy_store.connect() as db:
    lucy_store.publish(db, "stream.owner", "owner", {"text": "hello"}, src="owner:cli")
bus = lucy_bus.open_bus()
for m in bus.subscribe(["say", "tool.*"], after=0):     # after: the last number you have; without it, from now on
    print(m["id"], m["src"], m["body"])
    break
print(bus.query(conversation="m1", limit=20))           # also kind, src, dst, cause, item, text
```

A listener that was away goes on from its last number and misses nothing that is kept. `lucytop.plane.bus.subscribe` still works by topic, as before.

## Adding a kind

1. Add it to `config/data/message_kinds.yaml`: family, lane, who may send it, its topics.
2. Give it a strict shape and an example in `config/data/schemas/messages/<family>.json`.
3. Run `python3 tests/contracts/protocol.py`, which writes the reference below.
4. `python3 -m pytest -q tests/contracts` checks all of it.

A kind only you may send also goes in `OWNER_ONLY` in `storage/message.py`, which the security tests pin.

Who sends your kinds, the lane, the size and the cause are checked each time a message is written. The shape of a body, and who sends the other kinds, are checked by the tests, so that a small mistake there never undoes an act.

## Reference

`thread` is `{id, topic}`, a conversation; `hit` is `{id, strength, local_only}`, something found. After you forget something, a body may instead be `{forgotten}`.

<!-- reference: made by tests/contracts/protocol.py -->

### Speech: what participants say to each other

**`say`**: durable; from `owner`; to everyone; wants one `response`; may start a chain.
Topics: `stream.owner`.
The owner's exact words.
Body: `voice` string; `monologue` string; `from` string; `to` list of string; `door` string; `thread` thread; `ask` any; `text` **needed** string; `journal` integer; `filed` any; `correction` intent; `local_only` boolean; `mark` any; `statements` any.

```json
{"voice": "owner", "monologue": "stream", "from": "owner", "to": ["lucy", "luke"], "door": "mind", "thread": {"id": 812, "topic": "disk space"}, "text": "what is filling the disk?", "journal": 812}
```

**`deliver`**: durable; from `session`; to whoever it answers, or as given; wants one `response`.
What was typed into a voice: the words of what it answers, unchanged. note: what LucyTop put around them. Over the bound, the size and hash in place of the text.
Body: `text` string; `of` **needed** `say` / `response` / `handoff` / `note`; `note` string or nothing; `bytes` integer; `sha256` string. Needs either `text`, or `bytes` and `sha256`.

```json
{"text": "what is filling the disk?", "of": "say", "note": null}
```

**`ask`** (first used in M5): durable; from `session`; to `owner`; wants one `response`.
Body: `text` **needed** string; `choices` list of string.

```json
{"text": "Which folder may I clear?", "choices": ["Downloads", "Caches"]}
```

**`response`**: durable; from `session`, `librarian`, `tools`, `tasks`; to whoever it answers, or as given.
Topics: `plan.result`.
The one answer to an ask. A later one to the same ask is its next revision.
Body: `status` **needed** `working` / `answered` / `needs_you` / `failed`; `answer` string; `bytes` integer; `sha256` string; `origin` any; `hits` list of hit; `changes` list of any; `next` any; `more` any.
Body: `handoff` **needed** integer; `plan` string or nothing; `step` any; `state` **needed** string; `text` string; `thread` thread; `from` string. What came of a handoff (topic plan.result).

```json
{"status": "answered", "answer": "Docker images, 41 GB."}
```

**`utterance`**: durable; from `session`, `librarian`, `pane`; to everyone.
Topics: `stream.*`, `focus.*`, `mind.monologue`.
A voice's words in a conversation or its own stream.
Body: `voice` string; `pane` string or nothing; `monologue` string; `act` object or nothing; `text` string; `journal` integer or nothing; `condensed` boolean; `thread` thread; `from` string or nothing; `expanded` any; `confidence` any; `confidence_said` string or nothing; `mark` any; `statements` list of string; `task` string or nothing; `done` boolean; `to` list of string; `selfmod` any; `outcome` string; `version` any; `serial` any; `bytes` integer; `sha256` string; `door` string; `ask` any; `signal` string; `value` any; `n` any. Needs either `text`, or `bytes` and `sha256`.

```json
{"voice": "lucy", "pane": "C", "monologue": "stream", "act": null, "text": "Docker holds most of it.", "journal": 813}
```

**`handoff`**: durable; from `session`; to `session:lucy`; wants one `response`.
Topics: `plan.handoff`.
Body: `what` **needed** string; `why` string; `plan` string or nothing; `step` any; `initiative` any; `thread` thread; `from` string.

```json
{"what": "Clear old images", "why": "disk 92% full", "plan": "cleanup", "step": 1, "from": "luke"}
```

**`propose`** (first used in M5): durable; from `session`; to everyone; wants one `response`.
Body: `what` **needed** string; `why` **needed** string; `plan` string.

```json
{"what": "Clear images monthly", "why": "it fills in five weeks"}
```

**`agree`**: durable; from `session`; to everyone.
Topics: `chat.agreed`.
Body: `thread` thread; `plan` **needed** string; `by` **needed** string; `author` string.

```json
{"thread": {"id": 812, "topic": "disk space"}, "plan": "cleanup", "by": "lucy", "author": "luke"}
```

**`chat`**: durable; from `session`, `librarian`; to everyone.
Topics: `chat.*`.
What happened to a conversation; the topic says which (chat.queued, marked, merged, closed, ended, loop).
Body: `key` string; `kind` string; `id` integer; `thread` thread; `how` string; `what` string; `voice` string; `line` any; `journal` integer; `by` string or integer; `words` any; `why` string; `plans` any; `into` thread; `turn` any; `from` thread.

```json
{"key": "C", "kind": "say", "id": 4, "thread": {"id": 812, "topic": "disk space"}}
```

### Mind: what changes in the graph of ideas

**`idea.form`** (first used in M3): durable; from any part; to everyone.
One claim, anchored and sourced. Refused without about or source.
Body: `id` **needed** string; `claim` **needed** string; `form` string; `kind` **needed** `claim` / `question` / `intent` / `preference` / `composite` / `episode` / `conversation` / `know_how`; `author` **needed** string; `for` string; `about` **needed** list of any; `source` **needed** list of object; `confidence` **needed** number; `commitment` `none` / `tracked` / `planned` / `done` / `dropped`; `at` number; `access` number; `half_life` number or nothing; `last_use` number; `uses` integer; `valid_to` number or nothing; `made_from` list of string; `state` `live` / `dormant` / `superseded`; `local_only` boolean; `meta` object; `valid_from` number; `pinned` boolean; `by` string; `memory` string; `related` list of string; `said` boolean.

```json
{"id": "01JF8", "claim": "Photos re-sync causes the disk latency", "kind": "claim", "author": "session:lucy", "about": [{"ref": "disk:Macintosh HD"}], "source": [{"kind": "log", "locator": "#812"}], "confidence": 0.6}
```

**`idea.revise`** (first used in M3): durable; from any part; to everyone.
Body: `id` **needed** string; `claim` string; `form` string; `confidence` number; `source` list of object; `stale` boolean; `at` number; `access` number; `half_life` number or nothing; `last_use` number; `uses` integer; `valid_to` number or nothing; `made_from` list of string; `state` `live` / `dormant` / `superseded`; `local_only` boolean; `meta` object; `author` string; `said` boolean; `pinned` boolean.

```json
{"id": "01JF8", "confidence": 0.8, "source": [{"kind": "log", "locator": "#830"}]}
```

**`idea.link`** (first used in M3): durable; from any part; to everyone.
Body: `from` **needed** string; `type` **needed** `part_of` / `supports` / `contradicts` / `predicts` / `refines` / `about` / `similar` / `answers`; `to` **needed** string; `author` **needed** string; `confidence` number; `weight` number; `at` number; `form` string.

```json
{"from": "01JF9", "type": "contradicts", "to": "01JE2", "author": "session:luke", "confidence": 0.5}
```

**`idea.unlink`** (first used in M3): durable; from any part; to everyone.
Body: `from` **needed** string; `type` **needed** `part_of` / `supports` / `contradicts` / `predicts` / `refines` / `about` / `similar` / `answers`; `to` **needed** string; `author` **needed** string; `at` number.

```json
{"from": "01JF9", "type": "contradicts", "to": "01JE2", "author": "session:luke"}
```

**`idea.commit`** (first used in M3): durable; from any part; to everyone.
Body: `id` **needed** string; `commitment` **needed** `none` / `tracked` / `planned` / `done` / `dropped`; `cue` object; `holder` string; `at` number.

```json
{"id": "01JFA", "commitment": "tracked", "cue": {"stream": "dropbox.sync"}}
```

**`idea.dormant`** (first used in M3): durable; from `librarian`; to everyone.
Body: `ids` **needed** list of string; `at` number; `why` string.

```json
{"ids": ["01JF8"]}
```

**`idea.rehydrate`** (first used in M3): durable; from `librarian`; to everyone.
Body: `ids` **needed** list of string; `cue` string; `at` number.

```json
{"ids": ["01JF8"], "cue": "disk:Macintosh HD"}
```

**`idea.compose`** (first used in M3): durable; from `librarian`, `session`; to everyone.
Body: `id` **needed** string; `parts` **needed** list of string; `at` number.

```json
{"id": "01JFC", "parts": ["01JF8", "01JF9"]}
```

**`idea.supersede`** (first used in M3): durable; from any part; to everyone.
Body: `id` **needed** string; `by` **needed** string; `at` number.

```json
{"id": "01JE2", "by": "01JF8"}
```

**`idea.pin`** (first used in M3): durable; from `owner`; to everyone; may start a chain.
Body: `id` **needed** string; `pinned` **needed** boolean; `access` number; `confidence` number; `at` number.

```json
{"id": "01JF8", "pinned": true}
```

**`attend`** (first used in M3): live; from `librarian`; to everyone.
Body: `participant` **needed** string; `in` **needed** list of object; `out` list of string.

```json
{"participant": "lucy", "in": [{"id": "01JF8", "heat": 0.7}], "out": ["01JE2"]}
```

**`wake`**: durable; from `librarian`; to whoever it answers, or as given.
Topics: `initiative.nudge`.
Why a voice's turn was started, when nobody spoke to it.
Body: `voice` **needed** string; `event` **needed** string; `why` **needed** string; `thread` thread; `id` integer.

```json
{"voice": "Lucy", "event": "mind.surprise", "why": "the disk is filling up: full in about 5 days"}
```

**`schedule`** (first used in M5): durable; from `session`; to everyone.
Body: `topic` **needed** string; `chosen` **needed** string; `candidates` **needed** list of object; `why` string.

```json
{"topic": "c:812", "chosen": "luke", "candidates": [{"who": "luke", "score": 0.7}, {"who": "lucy", "score": 0.4}]}
```

### World: what the machine does, and what is done to it

**`observe`**: durable; from `librarian`, `collector`, `tools`, `lucytop`, `tasks`, `session`; to everyone; may start a chain.
Topics: `mind.surprise`, `mind.forecast`, `mind.forecast_hit`, `mind.episode`.
The world spoke: a reading that departed from what was expected, a routine event something was made from, or that nothing recorded what led to a message.
Body: `voice` string or nothing; `why` string; `stream` string or nothing; `value` any; `expected` any; `z` any; `felt` any; `wake` boolean; `kind` string or nothing; `episode` any; `habit` any; `lead` any; `bound` any; `full` any; `closed` any; `opened` any; `by` string or nothing; `at` number; `made` number; `topic` string; `event` integer.

```json
{"why": "the disk is filling up", "stream": "metric:storage:Disk used", "value": 92.1, "expected": 80.2, "z": 3.1, "wake": true}
```

**`state.changed`**: live; from `collector`, `lucytop`; to everyone; may start a chain.
Topics: `state.changed.*`.
Body: `count` **needed** integer; `baseline` boolean.

```json
{"count": 3}
```

**`logs.batch`**: live; from `collector`, `lucytop`; to everyone; may start a chain.
Masked system log lines; only the task runner reads them.
Body: an object whose fields aren't fixed; nothing of it is kept.

```json
{"lines": ["kernel: disk0 error"]}
```

**`exec.out`**: durable; from `owner`, `tools`, `librarian`; to `machine`.
Topics: `service.action`.
Body: `label` string; `domain` string; `action` **needed** string; `ok` **needed** boolean; `changed` boolean; `state` any; `text` string; `expected` any; `grant` any; `undo` any; `before` any; `after` any; `source` string; `decision` any.

```json
{"label": "com.example.sync", "domain": "gui/501", "action": "restart", "ok": true, "changed": true}
```

**`app.in`** (first used in M9): durable; from `tools`; to everyone.
Body: `app` **needed** string; `fp` **needed** string; `ref` string; `bytes` integer.

```json
{"app": "com.apple.Safari", "fp": "9f2c", "ref": "app.in/9f2c"}
```

### Control: what you decide, and what follows from it

**`decide`**: durable; from `owner`; to everyone; may start a chain.
Topics: `action.approved`, `action.rejected`.
The owner's yes or no to an action; its cause is the request.
Body: `id` **needed** integer; `kind` **needed** string; `risk` string; `state` **needed** string; `title` **needed** string; `note` any; `result` any; `why` any; `tool` any; `run` any.

```json
{"id": 12, "kind": "command", "risk": "changes", "state": "approved", "title": "restart sync"}
```

**`forget`**: durable; from `owner`; to everyone; may start a chain.
Topics: `knowledge.erased`.
What was forgotten, by name only; never its words.
Body: `forgotten` **needed** string; `by` **needed** string; `at` **needed** number; `memories` any.

```json
{"forgotten": "memory:m:1", "by": "lazy", "at": 1797480000.0, "memories": 1}
```

**`pause`**: durable; from `owner`; to everyone; may start a chain.
Topics: `pause.*`.
Body: `by` **needed** string.

```json
{"by": "cli"}
```

**`initiative`**: durable; from `owner`; to everyone; may start a chain.
Topics: `initiative.level`.
Body: `voice` **needed** string; `level` **needed** integer; `name` string; `by` string; `was` any; `at` number.

```json
{"voice": "lucy", "level": 2, "name": "Suggest", "by": "control", "was": 1}
```

**`laws`** (first used in M5): durable; from `owner`; to everyone; may start a chain.
Body: `version` **needed** string; `sha256` string.

```json
{"version": "7", "sha256": "ab12"}
```

**`grant`** (first used in M9): durable; from `owner`; to everyone; may start a chain.
Body: `to` **needed** string; `what` **needed** list of string; `until` **needed** number.

```json
{"to": "session:lucy", "what": ["app:Safari:type"], "until": 1797483600.0}
```

**`act`** (first used in M8): durable; from `owner`; to everyone; may start a chain.
Body: `tile` **needed** string; `button` **needed** string; `target` string.

```json
{"tile": "models", "button": "load", "target": "qwen"}
```

**`steer`**: durable; from `owner`; to everyone; may start a chain.
Topics: `mind.steer`, `mind.focus`, `chat.filed`, `chat.unmarked`.
The owner's hand on what a voice attends to, or on where one of their own lines is filed.
Body: `voice` string; `verb` string; `item` string or nothing; `ref` string or nothing; `by` string or integer; `text` string or nothing; `journal` integer or nothing; `focus` any; `thread` thread; `kind` string; `line` any; `words` any; `undone` any; `was` any.

```json
{"voice": "lucy", "verb": "focus", "item": "disk:data", "ref": "disk:data", "by": "owner", "text": "focus on the disk", "journal": 815}
```

**`action.proposed`**: durable; from any part; to `owner`.
Body: `id` **needed** integer; `kind` **needed** string; `risk` string; `state` **needed** string; `title` **needed** string; `note` any; `why` any; `tool` any; `run` any.

```json
{"id": 12, "kind": "command", "risk": "changes", "state": "proposed", "title": "restart sync"}
```

**`action.decided`**: durable; from any part; to everyone.
Topics: `action.*`.
Every later step of an action: started, finished, recorded, expired, stale, withdrawn.
Body: `id` **needed** integer; `kind` **needed** string; `risk` string; `state` **needed** string; `title` **needed** string; `note` any; `result` any; `why` any; `tool` any; `run` any; `ok` any.

```json
{"id": 12, "kind": "command", "risk": "changes", "state": "done", "title": "restart sync"}
```

**`draft`**: durable; from `owner`, `session`, `tasks`, `librarian`; to `owner`.
Topics: `draft.*`.
Body: `id` **needed** any; `kind` **needed** string; `target` **needed** string; `why` any; `door` string.

```json
{"id": 3, "kind": "prompt", "target": "lucy"}
```

**`settings.changed`**: durable; from `owner`, `librarian`; to everyone.
Body: `key` string; `value` any; `keys` list of string; `prompts` list of string; `by` string; `chars` integer; `changed` any; `moved_from` string.

```json
{"key": "bus.poll_seconds", "value": 0.5}
```

**`chain.saved`**: durable; from `owner`; to everyone.
Topics: `chain.*`.
Body: `name` **needed** string; `action` **needed** integer.

```json
{"name": "tidy", "action": 12}
```

**`habit`**: durable; from `librarian`; to everyone.
Topics: `habit.*`.
Body: `name` **needed** string; `kind` string; `run` any; `why` string.

```json
{"name": "restart-sync", "kind": "gone:launchd", "run": "chain:restart-sync:1:ab"}
```

**`selfmod`**: durable; from `librarian`, `owner`, `tasks`; to everyone.
Topics: `selfmod.*`.
A guarded change LucyTop made to its own memory settings, or its trial; the topic says which.
Body: an object whose fields aren't fixed; nothing of it is kept.

```json
{"name": "mind.tau_minutes", "version": 4}
```

**`init.run`**: durable; from `owner`, `session`, `tasks`; to `librarian`.
Body: `name` **needed** string; `by` **needed** string.

```json
{"name": "init.all", "by": "cli"}
```

**`initiative.act`**: durable; from `session`; to everyone.
Topics: `initiative.*`.
Body: `voice` **needed** string; `act` **needed** string; `why` string or nothing; `origin` any; `thread` thread.

```json
{"voice": "Lucy", "act": "stack_write", "why": "worth keeping", "origin": {}}
```

**`stack`**: durable; from `owner`, `session`, `librarian`; to everyone.
Topics: `stack.*`.
A page of the Stacks read, searched, written, archived or put back; the topic says which.
Body: `by` string; `voice` string or nothing; `ref` string or nothing; `kind` string or nothing; `why` string or nothing; `own` any; `body` any; `part` any; `bytes` any; `page_id` any; `thread` thread; `rev` any; `before` any; `to` string or nothing; `commit` string or nothing; `query` string; `hits` any; `memory` any; `action` any.

```json
{"by": "Lucy", "voice": "lucy", "ref": "projects/disk", "kind": "projects", "commit": "ab12cd"}
```

**`self.changed`** (first used in M5): durable; from `owner`, `session`, `librarian`; to everyone.
Body: `section` **needed** string; `revision` **needed** string; `why` **needed** string; `evidence` **needed** integer or nothing; `gauges` **needed** object.

```json
{"section": "perceptions", "revision": "a7b0089", "why": "owner feedback", "evidence": 4, "gauges": {"remaining": 0.8}}
```

**`breaker.tripped`** (first used in M5): durable; from `session`, `librarian`; to `owner`.
Body: `chain` **needed** list of integer; `why` **needed** string.

```json
{"chain": [4, 9], "why": "no new idea, link or outcome"}
```

### Plumbing: how the parts ask each other for things

**`recall.query`**: durable; from any part; to `librarian:recall`; wants one `response`.
What was asked of memory. for: asked by LucyTop for a voice's turn, about the words of its cause.
Body: `query` string; `k` integer; `kinds` list of string; `for` string.

```json
{"query": "what fills the disk", "k": 5}
```

**`recall.decided`**: durable; from `librarian`, `tools`; to whoever it answers, or as given.
Which way of looking answered, why, and what it cost.
Body: `rung` **needed** string; `why` string; `ms` **needed** number; `hits` integer.

```json
{"rung": "vectors+words", "why": "librarian answered", "ms": 41.2, "hits": 5}
```

**`tool.call`**: durable; from `owner`, `session`, `tasks`; to `tools`; wants one `response`.
Body: `tool` **needed** string; `args` object; `grade` string; `bytes` integer; `sha256` string.

```json
{"tool": "recall", "args": {"query": "disk"}}
```

**`tool.result`**: durable; from `tools`; to whoever it answers, or as given.
What a tool gave back. Over the bound: its size and hash in place of the text. Held back (sensitive, or a tool of Claude Code's own): its size alone. ms: null when the runner doesn't say.
Body: `tool` **needed** string; `ok` **needed** boolean; `ms` **needed** number or nothing; `text` string; `bytes` integer; `sha256` string.

```json
{"tool": "recall", "ok": true, "ms": 52.0, "text": "5 found"}
```

**`idea.strong`**: durable; from `librarian`; to everyone.
Body: `id` **needed** string; `text` **needed** string; `cites` **needed** integer.

```json
{"id": "idea:fly:1", "text": "the sync and the latency go together", "cites": 3}
```

**`memory.auto`**: durable; from `librarian`; to everyone.
Body: `id` **needed** string; `why` string; `text` string.

```json
{"id": "m:1", "why": "small", "text": "prefers short answers"}
```

**`llm.call`**: live; from any part; to `gateway`.
Topics: `llm.*`.
A model call, its size and what it cost; never its words. local_only in the envelope says it carried something kept local.
Body: an object whose fields aren't fixed; nothing of it is kept.

```json
{"profile": "lazy_answer", "provider": "claude", "outcome": "ok"}
```

**`pad.show`** (first used in M8): live; from any part; to `pad`.
Body: `pad` **needed** string; `path` string; `text` string.

```json
{"pad": "1", "path": "notes/a.md"}
```

**`pad.edit`** (first used in M8): live; from any part; to `pad`.
Body: `pad` **needed** string; `edits` **needed** list of any.

```json
{"pad": "1", "edits": [{"at": 0, "text": "x"}]}
```

**`pad.input`** (first used in M8): durable; from `owner`; to everyone; may start a chain.
Body: `pad` **needed** string; `text` string.

```json
{"pad": "1", "text": "looks right"}
```

**`sub`** (first used in M5): durable; from `owner`, `session`, `librarian`; to everyone.
Body: `participant` **needed** string; `topic` **needed** string; `level` **needed** `hear` / `murmur` / `speak`; `why` string.

```json
{"participant": "luke", "topic": "c:812", "level": "murmur"}
```

**`unsub`** (first used in M5): durable; from `owner`, `session`, `librarian`; to everyone.
Body: `participant` **needed** string; `topic` **needed** string; `why` string.

```json
{"participant": "luke", "topic": "c:812"}
```

**`system.topology`** (first used in M6): live; from `lucytop`; to everyone; may start a chain.
Body: `components` **needed** list of object.

```json
{"components": [{"name": "librarian", "state": "up"}]}
```

**`system.map`** (first used in M6): live; from `lucytop`; to everyone; may start a chain.
Body: `edges` **needed** list of object.

```json
{"edges": [{"from": "session:lucy", "to": "librarian:recall", "n": 4}]}
```

**`journal`**: live; from any part; to everyone.
Topics: `journal.*`, `episode.ended`.
An entry was written to the journal; the journal has it.
Body: an object whose fields aren't fixed; nothing of it is kept.

```json
{"id": 1, "kind": "reply", "episode": "lucy-claude|C|1"}
```

**`knowledge`**: live; from any part; to everyone.
Topics: `knowledge.*`.
Body: an object whose fields aren't fixed; nothing of it is kept.

```json
{"indexer": "manuals", "done": 10, "total": 90}
```

**`memory.novel`**: live; from `librarian`; to `tasks`.
Body: an object whose fields aren't fixed; nothing of it is kept.

```json
{"text": "x"}
```

**`librarian.summary`**: live; from `librarian`; to everyone.
Topics: `librarian.summary*`.
Body: an object whose fields aren't fixed; nothing of it is kept.

```json
{"text": "3 services changed", "parts": [], "events": 3}
```

**`mind`**: live; from `session`, `librarian`; to everyone.
Topics: `mind.working_set`, `mind.now`, `mind.share`.
What is in mind just now; rebuilt, never kept.
Body: an object whose fields aren't fixed; nothing of it is kept.

```json
{"voice": "lucy", "entered": ["disk"], "left": []}
```

**`pipeline`**: durable; from `librarian`; to everyone.
Topics: `pipeline.*`.
pipeline.started, .step, .done, .failed: a run of the mind's upkeep (knowledge/pipeline.py). gave: how much a step gave, never what.
Body: `pipeline` **needed** string; `run` **needed** string; `step` string; `state` `started` / `done`; `ms` integer; `gave` object; `steps` integer; `why` string; `tries` integer; `again` boolean.

```json
{"pipeline": "twins", "run": "run:01ab", "step": "find", "state": "done", "ms": 12, "gave": {"pairs": 1}}
```

**`dream`**: live; from `librarian`; to everyone.
Topics: `dream.*`.
Body: an object whose fields aren't fixed; nothing of it is kept.

```json
{"state": "dreaming"}
```

**`task`**: live; from `tasks`; to everyone.
Topics: `task.*`.
Body: an object whose fields aren't fixed; nothing of it is kept.

```json
{"run": "r", "name": "log_summary"}
```

**`models.pull`**: live; from `tasks`; to everyone.
Body: an object whose fields aren't fixed; nothing of it is kept.

```json
{"model": "qwen", "pct": 10}
```

**`server.health`** (first used in M6): live; from `tools`; to everyone; may start a chain.
Body: `server` **needed** string; `state` **needed** `absent` / `installed` / `stopped` / `starting` / `ready` / `busy` / `idle` / `stopping` / `unhealthy`; `leases` **needed** integer.

```json
{"server": "ollama", "state": "ready", "leases": 0}
```

**`model.ready`** (first used in M6): live; from `tools`; to everyone; may start a chain.
Body: `server` **needed** string; `model` **needed** string.

```json
{"server": "ollama", "model": "local"}
```

**`summary`**: live; from any part; to everyone; may start a chain.
Topics: `summary.*`.
Body: an object whose fields aren't fixed; nothing of it is kept.

```json
{"host": "h", "sections": 4}
```

**`store`**: live; from any part; to everyone; may start a chain.
Topics: `store.*`.
Body: an object whose fields aren't fixed; nothing of it is kept.

```json
{"rows": 10, "used_mb": 90.0}
```

**`backup`**: live; from `collector`; to everyone; may start a chain.
Topics: `backup.*`.
Body: an object whose fields aren't fixed; nothing of it is kept.

```json
{"why": ""}
```

**`ui.freeze`**: live; from any part; to everyone; may start a chain.
Body: an object whose fields aren't fixed; nothing of it is kept.

```json
{"ms": 5400}
```

**`bus`**: live; from any part; to everyone; may start a chain.
Topics: `bus.*`.
Body: an object whose fields aren't fixed; nothing of it is kept.

```json
{"after": 1, "oldest": 9}
```

<!-- end of the reference -->

An explicit owner input-kind correction adds `correction` to the existing `say` body and the original journal references. Its value is the requested kind. Automatic and learned routing leave this field absent. The original words, journal link, owner source and conversation remain the provenance. A local-only owner line also marks its journal references and body `local_only`, so a local correction is excluded from routing examples. Erasing the original line removes that example through the existing erase path.
