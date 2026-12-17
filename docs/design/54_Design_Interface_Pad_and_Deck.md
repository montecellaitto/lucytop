# 54 · The interface: the Tauri app, the Pad and the control deck

**Status:** DESIGN, Dec 16 (synced late Dec 16: Insight, the system map's named blocks, the behaviour panel, the usage meter; Dec 17: the Reply, Say from any app, tiles that act, the Models view, Insight tied to tasks, the system map from live structure, ideas that form on their own, §12). From the owner's flow study of Dec 16 ("LucyTop flows, v1": five boards, eighteen flows and a clickable prototype) and the architecture review (52 §G). The owner's rulings are in 23 (Dec 16 section) and marked **(Ish, Dec 16)**. Points the study marked as guesses are listed in §9 and stay open.
**Builds on:** 28 and 36 (Home and Control rebuild), 44 (the readable mind), the Dec 14 "Lucy's mind, readable" design (the attention map). **Architecture:** 52. **Mind theory:** 55. **Order of work:** 53, as milestones in 56 (M7 the app and deck, M8 the Pad and catalogs, M9 Insight).
**Names:** 12 (nomenclature) still holds for the terminal client. New names here: the Pad, the control deck, the dock, window modes, Talk, the Situation card.

## 1. What gets in the way today (from the beta notes)
- **Talking depends on where you are.** Lucy's pane, Lazy and the Mind window each have their own input; from Home or F8 you can't answer a voice without leaving (B41, B47).
- **The voices move; the conversation doesn't.** F4 and F9 swap Lucy and Luke between columns. Three AIs and nothing explaining them (B31, B46).
- **Decisions live far from where they start.** Proposed in Lucy's pane, approved in F8 section 0, shown in F10 Happening: three screens for one yes.
- **The mind is a separate window.** To see why Lucy said something you leave what you were looking at (B35, B49).
- **Same key, different meaning.** `?`, `D`, `q` and `Esc` change by view; F8 has three names (B32, B39, B46).
- **Control isn't flexible enough (Ish, Dec 16).**

## 2. The main surface: a Tauri desktop app
**Decided (Ish, Dec 16).** The app is a client, not the brain: the Python daemon, `lucyd` (52 §11.16; collector, librarian, task runner, session host, tools host as its children), keeps running as the login service and speaks to the app over a loopback WebSocket with a pinned protocol version, so closing the app stops nothing. The front end is web code in the system webview (WebKit on macOS) with a small Rust shell.
- **Native where it helps:** several native windows (Spread mode), menu bar and tray (Glance mode), a system-wide F12, notifications, files dropped onto the Pad, and the Say and Reply overlay over any app (§12.2).
- **Per-window permissions:** Tauri capabilities let only instrument windows call owner-door commands. The Pad's frames never can.
- **The terminal** is xterm.js on a PTY the daemon owns (no tmux). The bare terminal client stays for SSH and quick checks, drawing Work, Focus, Mind and Talk as text layouts.
- **Smooth, not choppy (Ish, Dec 16).** The daemon sends state plus deltas; the client animates between them. Values glide (~200 ms), only what changed moves, views slide in from where they were opened (~180 ms), graph nodes drift between rings instead of teleporting, 60 fps with bursts batched per frame. Motion explains a change and stops; only live work loops. Reduced motion turns loops into still marks. The terminal client keeps the layout with no animation.

## 3. Two kinds of surface
**The Pad is a dynamic I/O system, not a chat and not a control panel (Ish, Dec 16).** Charts, readouts and controls live on a fixed control deck.

| Kind | What it is | Examples | Owner doors |
|---|---|---|---|
| **The Pad** | A dynamic input and output space. Any view can be shown or edited by the owner, a voice or a tool; whatever the owner does in it is a `pad.input` event on the machine bus | Idea board, notes, file browser, prompt and skill editor, tool output, renderers voices generate on the fly | Never |
| **Instruments (the control deck)** | Fixed, tested layouts where every control is always in the same place | Talk with Mike, task list, terminal control, Decisions, the mind stream, the mind graph, the system map, the Catalog, the Machine deck | Only here |

### 3.1 The Pad
- **Output:** a voice writes a list, a draft, a plan, a prompt version or a tool's output onto the Pad as content to work with, not as a reply (`pad.show`, `pad.edit`).
- **Input:** the owner types, edits in place, strikes out, reorders, pins, pastes or drops a file. Each change is a typed event (edited, struck, pinned, dropped) the voices hear in the mental corpus, not a sentence. Nobody needs to ask "how many days?" in Talk: the owner changes the content and the voices pick it up.
- **No turns.** Nothing on the Pad waits for a reply and there is no message history; the state of each view is the conversation.
- **Inputs feed the mind.** What the owner touches is the strongest signal of focus, so `pad.input` raises attention on its target. What is on the Pad is experience: recallable, focusable, and `local_only` when it comes from the screen or private files.
- **Shared.** Voices see what the owner sees and the owner's marks; each block shows who put it there.
- **Markdown and text first (Ish, Dec 17).** Most of what is on the Pad, when it works as a scratch pad or a shared workspace, is Markdown or plain text, so the default view is a live Markdown and text editor that the owner and the voices write in together (authored blocks, marks, `pad.input` per change). Every other renderer is for content that needs more than text.
- **A view is a target plus a renderer.** Renderers are an open set **(Ish, Dec 16: it must render anything, even things not thought of yet)**: when nothing fits, a voice writes a scratch renderer, a kind of tool (52 §4), kept only if the owner chooses. Renderers are sandboxed by construction: they get only the data the daemon hands them and can only emit `pad.input`; no network, files or tools. A renderer can never carry an approval, a forget, F12 or any owner door.
- **Every view states its condition in one boxed line** (from the ID-scan reference): waiting ("point the Pad at something"), working (what, how far, how to stop), nothing found or failed (red, plain words, always a next step), results (cards). The same four states apply to every tool and voice: a recording, a computer-control session, the AI itself (LISTENING / THINKING / OFFLINE: lines queued).
- **One view at a time, with back and forward;** recent views in the rail; `w` pops one out into its own window.

| Target | Renderer | The owner can |
|---|---|---|
| An idea | Idea board | Write with the voices; Lucy adds evidence, Luke structure; it can become a Stacks page |
| The owner's notes | Notes | Write, pin, link to what they're about |
| A folder or file | File browser, viewer | Browse, open, edit through the guard |
| A prompt, skill or setting | Editor with diff | Edit, then apply as a versioned change (save raises its Decision) |
| A plan, memory or Stacks page | Its own view | Read, edit, link |
| A tool's output | Media or file viewer | Look, keep, attach to an idea |

**Owner notes** (`n`, or "note: …" on the Say line) are owner words: each goes into `state.sqlite3` as an owner item, written only through an owner door, with lineage to what it is about. Indexed for recall, counted as the owner's word for confidence, erased by the owner's forget with everything distilled from it. Voices read notes but never edit them; Mike distills them into a short list (Backup, Disk, Rule…) with no timestamps, and a voice that acts on a note cites it.

### 3.2 The control deck
Fixed in place so the owner always knows where to look, but no longer one rigid screen. Each of today's Lucy Control sections becomes a deck panel that can be filtered (`/` across every view), combined (two to four side by side) and saved as a board; boards are tabs on the deck. Asked ("what's spending tokens this week?"), Mike opens the right panels already filtered. Section numbers 0–9 stay as shortcuts. Rows open their document beside them; a save raises its Decision.

**The Machine deck (Ish, Dec 16).** Today's nine Home tiles (compute, machine, network, storage, apps, users and services, Docker, connections, logs) as live thumbnails. Opening one gives a full view of exactly what it showed, drawn better: headline numbers, the trend with history, the breakdown, a table, the changes and journal around it, and Mike's one-line gist. One source, two sizes: a thumbnail and its full view read the same reader, so they never disagree. Live from `state.changed.<job>`, batched per frame. Each full view carries action buttons that really act (bring an app to the front, Wi-Fi on or off; §12.3). Machine events stay here; they enter the idea graph only when someone turns one into an idea.

**The system map (Ish, Dec 16).** An instrument, drawn like the real architecture and alive. Stores are real nodes (the log's `bus/` segments (yearly or by size) and `bus-index`, `state.sqlite3` (the world record), `knowledge.sqlite3` with its vectors, `mind.sqlite3`, the Stacks and catalog repos, `baseline`/`catalog`, and config; 57 §2). Each process is a box holding the functions that actually run in it, so the owner sees which function is writing to the log or which database right now. The flow is drawn as it is built (57, Dec 17): the daemon is the collector plus the machine bus writer; machine readings go to the world record and the live `world/` channel, which is not kept; only surprises, owner and voice lines, ideas, acts and responses go through `bus.append` (from any process, under SQLite's lock; acts via the outbox in `state.sqlite3`) into the log's segments, and fan out after commit on the machine bus; `state.changed` rides a live lane that is not kept; in the mental corpus, the voices hear, murmur or speak, with Mike scheduling who speaks; the librarian in the daemon folds the log into `mind.sqlite3` and indexes `knowledge.sqlite3`; databases sit along the bottom with their writers. A pulse is a message moving now, amber is waiting on the owner, dashed is quiet, a broken hop turns red where it broke with the next step beside it. Click a box to go to its part of the app (§12.6); a function's detail shows its last messages and rows written; click a store for who read and wrote it in the last minute. Data: one compact `system.map` event a few times a second (per-edge and per-store counts, last message, errors); the renderer animates from counts and never reads raw traffic. Positions come from 52's diagrams and move only when the architecture does; what is drawn comes from the live `system.topology` (§12.6).
- **Shape (Ish, Dec 16, canvas board 6).** It includes the collector. Icons by kind (process, function, database, socket). Links are dark curved elbows that light up only when used, both ways (the ask out and the answer back), and traffic shows only when it actually happens, with a timeline to scroll back. Not overloaded.
- **Named blocks (Ish, Dec 16).** The map must show where work leaves, where results come back and where an answer came from, so it draws 52 §3.4's blocks by their names: Execution out (`exec.out`), Application in (`app.in`), a separate tools host, the librarian as a mental corpus member, the retrieval decision (`recall.decided`, with its seven rungs: exact record, full text, vectors, graph walk, source pointer, look at the machine, a model) and the six memory-state blocks (`memory.state`: the log, the graph, front of mind and working sets, the Stacks, the world record and index, know-how). Names change only together with 52.

**The Catalog (Ish, Dec 16).** Tools, skills and prompts in one list (52 §4.1): kind, name, version, who shaped it, what it chains with, kept or disposable. Filter by kind, search by meaning, save a filter as a board. Each item has its history; editing a prompt opens the prompt editor on the Pad; picking several and pressing `c` builds a chain. A voice checks the catalog before writing something new and says "using your screen_record v3" in the stream.

**Insight (Ish, Dec 16; 52 §6.2).** A live view of any window LucyTop works in. Each running computer-control session is a thumbnail, like the Machine deck, opened from the task list or the session's entry in the dock; Glance can show them all. The full view shows the window's structure (the accessibility tree with the voice's target highlighted), the current and next step, the route in use (script, accessibility, browser, vision) and what the session has spent. **Structure and steps by default; the window's picture only when the owner asks** (captured per window by the signed helper, streamed to the app only, never sent to a voice without the vision grant). Pause, take over and hand back are owner keys; the helper refuses synthetic input into Insight itself. It reads the session's journaled steps, so it is a live window onto the log. **Tied to tasks (Ish, Dec 17):** every running task with a window opens its Insight from the task list, showing only that task's steps (each step carries its task id), and Insight is a node on the system map, fed by application in (§12.5).

**The Models view (Ish, Dec 17; 52 §10.4).** Local LLM controls and connections: each provider (the Claude Code subscription, Ollama, OpenAI-compatible servers) with its state, loaded models and GPU memory; load and unload a model, start and stop a server; the server registry (`servers.yaml`, owned or adopted) with each server's leases and idle stop; the hardware probe's suggested tier (T0 to T4, T0 the default; on 16 GB the local model runs only when Ish asks) and `--doctor`'s list of what is missing; pull progress with Cancel; the profiles that say which model serves which kind of task (routes per role); the `local_only` switch. Installs and pulls are heavy and go to Ish through Mike (52 §11.16). Every provider is also a node on the system map, wired to the task runner and the session host.

**The behaviour panel (Ish, Dec 16, canvas board 7).** A deck instrument for managing how the AIs behave: each voice's Initiative, the usage budget and its reserve, Mike's routing record (re-routes, corrections), and the grants in force. Changes are owner doors, as today.

**The usage meter (55).** Usage left and burn rate sit on the status strip and the deck. Mike says plainly when he holds a voice back to save budget; the reserve for the owner is shown and is never spent by a voice.

**The mind graph (Ish, Dec 16): the Dec 14 attention map, ideas only.** Focus in the middle; distance means attention; when the focus moves the map turns (the new focus comes in, the old one moves aside and leaves a trail); untouched ideas drift out, fade and are set aside; links are named with verbs and a one-line reason (solid supports or part of, dashed guess, red goes against); arrived and set-aside lists; an idea formed on its own (by a voice or the arithmetic; ideas form from the stream, never on command, 55) arrives marked `?` until the owner keeps or drops it; at most 12 in view; a terminal text version underneath. Changed from Dec 14: **ideas only, never machine events**; ring colour says whose idea (the owner, Lucy, Luke, Mike, the librarian); the focus history is an order of steps with no clock times. Steering: `f` focus, `+` keep, `-` let go, `c` right, `w` wrong, `g` group (there is no generate key), `?` why.

**The stream and the graph fit together.** Every stream line is tagged with the idea it's about. A line pulls its idea toward the centre; an idea nobody thinks about drifts out. Click a node and the stream filters to its lines; hover a line and its node lights. A steer on a node or a line focuses the same idea and shows in the stream as the owner's line. The mind stream and the attention graph stay visible features **(Ish, Dec 16)**.

## 4. The layout and the dock
**Work (default):** Talk on the left, the Pad in the middle, the Mind on the right, the status strip on top, the dock along the bottom.
- **Talk.** The conversation with Mike, who brings Lucy and Luke in. Every answer to anything the owner asks lands in the Reply, just above the Say line (§12.1). A Situation card on top, distilled when the owner looks or a conversation ends (now, who is doing what, what's needed). The Say line at its foot carries whatever is selected on the Pad as a chip, so "why is this so big?" needs no context. Talk reads like messages (voice disc with a letter and a mark, ◆ for Mike; a voice is never dressed as a person), roomier type than the HUD.
- **The Mind column.** The stream of thought (Lucy, Luke, the librarian, Mike) with a small idea graph on top; `m` opens the graph full size.
- **The status strip.** Condition colour, each voice's state and what it's thinking about, live readouts with trends (CPU, disk, network, memory), front-of-mind and tracking counts, what waits on the owner, F12.

**The dock: always present in every mode (Ish, Dec 16).** It can shrink, never close.
| Part | What it is | Built on |
|---|---|---|
| Terminal | A real shell, always one keystroke away: Lazy's real zsh with the router on top; nothing runs without the owner's Enter. A voice that needs a command drafts it here | A daemon-owned PTY (xterm.js in the app) |
| Terminal control | Every shell and voice session, what is running in each, commands waiting for Enter; watch, take over or stop any of them; F12 stops all | The PTY list, the journal, Lazy's queue |
| Task list | Everything in flight: open loops, Luke's plans and steps, background tasks, computer-control sessions and grants, Decisions waiting. Sent and pulled by Mike | Open loops, plans, `tasks`, `actions`, session grants |

## 5. Window modes
**Whole layouts, not just a pane (Ish, Dec 16).** A window holds a mode; a mode arranges views across the whole window; a view is a target plus a renderer. Every mode uses the same live parts, so nothing reloads when switching, and every mode keeps the dock.

| Mode | Key | Layout |
|---|---|---|
| Work | ⌘1 | Talk, the Pad and the Mind side by side (default) |
| Focus | ⌘2 | The Pad fills the screen; Talk shrinks to the Say line, the Mind to its latest line |
| Mind | ⌘3 | The graph full size with the stream beside it, Talk docked |
| Talk | ⌘4 | A big conversation, the Pad as a side panel |
| Watch | ⌘5 | Mission-control wall: front of mind, tracking, the system map, readouts, what waits. Read-only until something is picked |
| Spread | ⌘6 | Pad views popped out into their own windows or displays, each still the same live Pad |
| Glance | ⌘7 | A thin floating strip or menu-bar item: condition, front of mind and a Say line |

Switch by key, by clicking the mode in the status strip, or by asking Mike. Modes can follow the work (a computer-control session opens Focus with its live steps; coming back after a while opens Watch with the Situation card), but Mike only offers; a voice never switches the owner's mode. The owner can save a layout as a named mode. Watch, Spread and Glance belong to the desktop app.

## 6. Modelled on the mind (Ish, Dec 16)
- **Front of mind and tracking.** Not everything is a command. Front of mind holds a few items; it has no fixed size: its capacity is a dial with gauges (no hard caps; settled Dec 17, 57 §17). Tracking is one line each, no steps and no shell ("backup drive back Monday"); an item moves to front of mind when it needs the owner or is pulled up. The strip always shows the counts. Only real work gets a plan and a checklist.
- **Voices listen, react, inject.** Every voice reads the mental corpus through its own lens: Lucy what to do, Luke what it costs and means, the librarian what happened before, Mike what the owner needs to know. A thought can be revised, and the old version stays visible as "was".
- **Ideas change, and groups become ideas.** A stored idea keeps its history when updated. Selecting ideas and pressing `g` writes them as one: a real idea with its own node, summary and votes, marked when a member changes and updated only when someone accepts the change. Groups nest.
- **Tools are personal, malleable, chainable, disposable** (52 §4): they start from the owner's last version, chain on the Pad with lineage, and a scratch tool goes away when its job ends unless kept (`k`).

## 7. Approvals, conditions and borrowed patterns
- **Every approval goes through Mike (Ish, Dec 16).** Permission requests from Lucy, Luke, tools and sessions land in one Approvals queue, shown in Talk and on the deck's Decisions panel; they are the same item and answering either closes both. Mike presents; only the owner's `y` acts.
- **GO / NO-GO poll (mission control).** Each Decision card lists who weighed in (Lucy GO, Luke GO with a "but", checks that ran). The owner is the flight director.
- **Say what's in transit (The Martian's comms delay).** When the AI is offline or busy, a line shows "queued · delivers when Lucy is back", never a silent drop.
- **One timeline.** Happening becomes one ordered story: what the machine did, what the voices did, what the owner approved, told by Mike in plain words.
- **Plans run as checklists.** Lucy ticks steps with receipts; a stopped step says why and waits.
- **One condition for the whole ship (LCARS).** The frame colour shows NORMAL, WAITING ON YOU, PAUSED or AI OFFLINE.
- **Every flow ends with a receipt:** what happened, where to see it, how to undo it. `Esc` goes back one step, always, and never quits.

Patterns only: LucyTop keeps its own palette and type and copies no film or LCARS shapes or lettering.

## 8. Look
**Decided (Ish, Dec 16): warm frame, cyan status.** The Dec 14 look stays: warm dark ground, coral Lucy `#ff7a59`, sky Luke `#7cc4ff`, sand Lazy `#e7c26b`, idea purple `#d6a8ff`; JetBrains Mono for anything the machine says, IBM Plex Sans for reading. Hermes cyan `#3fe0cf` is used only for live readouts and Pad states. From the references: panel title boxes with a kicker and a one-word status (Hermes); the Pad as the centre viewport; tick-scale readouts; reading is soft (Talk), status is sharp (frame, readouts, states).

## 9. Keys: one meaning everywhere (proposal)
| Key | Today | Proposed |
|---|---|---|
| `o` | Toggle on/off | Open anything on the Pad (toggle moves to `t`) |
| F2 F3 F7 | Home; Connections; Logs | The same views on the deck |
| F4 F9 | Swap Lucy or Luke into the column | The Say line; F9 with `@luke` typed |
| F5 | Focus Lazy | Focus the terminal in the dock |
| F8 | Lucy Control / Ctl / Decisions | Decisions; `o` opens any other Control view; saved boards stay as tabs |
| F10 `m` | The Mind window; graph in Attention | Show or fold the Mind column; `m` opens the graph |
| `?` | Ask on Home, help elsewhere | Ask why about the selection; help is only F1 |
| `a` `x` `e` | Approve, reject, edit in F8 | The same, on any Decision card wherever it shows |
| `f` `+` `-` `c` `w` | Steer, Mind window only | Steer any mind line, graph node or Pad block |
| `n` `p` `z` | Varies by view | Note; pin a block; the Pad full width |
| `Esc` | Back, sometimes nothing (B35) | Back one step, always; never quits |

## 10. The eighteen flows (summary)
Each flow ends in a receipt. Full step-by-step boards are in the Dec 16 flow study.
1. **Ask about what you're looking at:** open a Machine tile, the Say line opens with it attached, Mike passes the words verbatim, Lucy answers citing her sources.
2. **Lucy acts:** propose, poll, `a` then ⚠ y, running in the card and strip, done with what changed and how to undo.
3. **Luke plans, Lucy acts:** a plan as a checklist; Mike states where they agree and differ; the owner settles (`go`, `go lucy`, `e`).
4. **Steer the mind:** from the stream or graph, `f + - c w S`; the steer is a "You" line, `U` undoes it.
5. **Lucy needs your shell:** she drafts a command into the dock's terminal; only Enter runs it; the output lands on the Pad.
6. **While you were away:** the frame turns amber, no pop-up; Mike's three-line catch-up when the owner looks.
7. **The AI is offline:** the frame turns red, one banner, lines queued and delivered in order later.
8. **First run:** Mike greets; one plain first decision (the search model download); a skippable tour; Initiative chosen.
9. **Work it out on the Pad:** notes, a voice's editable breakdown, the owner's marks, a checklist that raises its Decision.
10. **Read a prompt and change it:** on the Pad, a voice's suggestion in place with a margin note; save raises a Decision with the diff; `u` restores.
11. **Work through an idea together:** a page with authored blocks that becomes a node in the graph, and later a plan, a habit or a Stacks page.
12. **Make Control fit:** Mike opens deck panels side by side; the owner saves them as a board.
13. **A tool puts its output on the Pad** (example: screen recording): Mike routes to the tool, not a voice; the clip is `local_only` with lineage.
14. **Lucy works an app (computer control):** one bounded session grant through Mike (goal, apps, allowed routes, steps, time); the route ladder picks the most structured route; work stays in background windows; live steps with accessibility snapshots, watched in Insight; send, delete, pay and settings changes still go to the Approvals queue; nothing from the screen goes to Claude without the vision grant; F12 ends all.
15. **Keep track without a plan:** one line to Tracking; it moves to front of mind when the event happens.
16. **The voices change their minds:** inject, react, revise with "was"; nothing reaches the owner until it needs them.
17. **Group ideas into a new idea:** `g`, Luke drafts the summary, the owner shapes it; member changes are marked.
18. **Chain tools and throw one away:** Mike builds a chain from the owner's tool plus a scratch one; the scratch one is kept only with `k`.

Not drawn yet: F12, forget, the Stacks and settings changes. They follow the same rules: one card, a poll where voices weighed in, ⚠ before anything that deletes, and a receipt.

## 11. Open questions for the owner
- One Pad, or one per idea or project? Does a Pad the owner keeps become a Stacks page?
- When a voice has something to show while the owner is typing on the Pad, it offers; otherwise it shows. Right?
- Approve from Talk, or only from the full card?
- Which mode opens by default: Work, or Watch when something waits?
- Does the mind graph follow one voice's focus at a time, or the shared mind with a toggle per voice?
- Who names a new idea: the voice that raised it, with Mike tidying the name?
- Does a tracked item ever expire on its own?
- Does the whole frame change colour with the condition, or only a chip?
- System map: message contents on hover, or counts only (private content stays local either way)?
- Are Claude Code skills and LucyTop tools one catalog, or two kinds side by side?
- Are deck boards per project?
- One view at a time on the Pad, or two side by side?
- Which flow is used most days, to take to full screens next?
- Insight: where does a session's thumbnail live by default, the deck or the dock? (The architecture's reading: the deck.)

Guesses from the study still to confirm: the sci-fi feel going further (corner brackets, a faint grid, an elbow frame); Talk, Pad and Mind side by side as the default with Talk and Mind folding on a narrow screen; `o` taken from today's toggle.

## 12. The interface rulings of Dec 17 (§J)
From the owner's review of the canvas on Dec 17 (flow study boards 3, 5, 6 and 8). The back end of each is in 52 §10; the plan places them in M5, M6, M7 and M9 (56).

### 12.1 The Reply: one place every answer lands
- **One slot,** directly above the Say line, in the same place in every mode; in Glance it shrinks to a pill in the status strip. Every answer to anything the owner asks lands there and nowhere else (Ish: "one standard place to receive a response").
- **One shape every time** (board 8): the status, re: what was asked, the answer first, ◉ where it came from (memory, rung, voice, source), what changed (each with undo), anything needed from the owner (the same item as in Approvals: answering either closes both), and one link to more on the Pad.
- **It updates in place.** An answer moves from working to needs you to answered, or to didn't work, as revisions of one `response` (52 §3.2), never new bubbles. Several open answers stack in the slot. It survives an app restart.

### 12.2 Say and Reply from any app
**Say and Reply are the one chat, reachable from anywhere (Ish, Dec 17: "one place to chat is everything; if I am doing something in another app I can send and receive through there").** A small always-on-top overlay with the Say line and the Reply, opened by a global hotkey or the menu-bar item (guess: ⌥Space), over whatever app the owner is in. It never takes focus from that app. The app in front rides along as context: it carries where the owner was (the front app and window) and the selected text only if the owner allows it; what it captures is `local_only`.

### 12.3 Diagrams that scroll, buttons that act
- **Every diagram scrolls and zooms,** with less detail when zoomed out (the system map, the mind graph, the Machine deck's full views).
- **Buttons do real things (Ish, Dec 17).** An opened Machine tile carries action buttons like an app's: bring an app to the front, quit or restart it, turn Wi-Fi or Bluetooth off, prune Docker. Each button is a catalog tool declared by the tile with its grade. The owner's press is the owner's own act and runs through execution out at once; a risky one asks `y` first. A voice asking for the same act goes to Approvals instead. The button shows working until the next reading confirms the change, and the receipt lands in the Reply, with undo where possible.

- **Fixed heights, own scroll (Ish, Dec 17: "the timeline should clearly scroll, not get longer"; "same with all the sections in the control deck cards").** The system map's timeline and every list or section on a deck card keep a fixed height and scroll inside themselves; they never grow the card or the page. Table headers stay sticky, and the newest chain or row is on top.

### 12.4 Local models are visible
The Models view (§3.2): Claude Code, Ollama, OpenAI-compatible servers and plugins; load and unload, start and stop servers, GPU memory, profiles per job with their fallbacks, the `local_only` toggle, and a "lean on local" response dial (no caps). The system map has a Local models box (the gateway to Ollama and the other servers); a lease lights a server's box. Today's `--models` and F8 4 (Models·GPU) carry over.

### 12.5 Insight, wired in
Insight is on the system map and in the clickable mock-up: a rail item, "watch background", tied to its task in the dock and fed by application in. The task list opens a task's Insight, and Insight shows only that task's steps.

### 12.6 The system map, from the real app and computer
- **Drawn from live structure:** `system.topology` names the processes and their functions, the stores, the apps in use, the providers and the Insight sessions, so the map always matches what is actually running.
- **Apps and executions are always wired in,** through execution out and application in (with `jobs/apps.py`); the Tauri app shows as chips (Say and Reply, deck, Pad and dock, Approvals, Insight); local models and Insight are nodes too.
- **Wires go around boxes, never through or behind them (Ish, Dec 17).** Orthogonal routing (guess: a layered layout engine such as ELK); links stay dark elbows that light up only when used.
- **Clicking a box takes the owner there (Ish, Dec 17: "clicking in the system map takes me to the relevant area of the app").** A click on a box opens the matching part of the app, and Back returns to the map: apps → the Apps tile; execution out and application in → Insight; local models → Deck: Models; the librarian, recall and the graph → Mind mode; a voice → Talk; the terminal and the task runner → the dock. The last messages and rows written stay a hover or a side detail.
- **Who listens and who speaks (57 §5b).** The map shows the subscriptions (`sub`/`unsub`: who hears, murmurs or speaks on which topic) and Mike's `schedule` decisions, so "why did Luke speak?" is one click.
- **The timeline is less granular (Ish, Dec 17).** It groups events into named chains: one ask through to its response is one line that opens into its steps (a walk along `cause`).

### 12.7 Ideas form on their own
No Generate button on the mind graph (Ish, Dec 17; 55 "Form"). New ideas appear as they form out of the stream, for example when a listening voice notices a link, marked with their author; an arithmetic idea arrives marked `?` until the owner keeps or drops it, or it fades unused.

### 12.8 Documents on the Pad
The Pad renders documents (board 3): pages to read, select a passage to ask about it, edit a copy, export, and margin notes. The renderer is chosen by kind; an unknown kind gets a sandboxed renderer made on the fly (§3.1). **The Pad has to render anything, even beyond the ready-made views (Ish, Dec 17);** the ready-made views are a start, not the list, and Markdown and plain text stay the default for scratch work and collaboration.
