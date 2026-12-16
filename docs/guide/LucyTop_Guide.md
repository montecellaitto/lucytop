# LucyTop user guide (beta)

This is the whole guide in one file. The [README](README.md) has the contents and the capability index.

The guide describes the LucyTop beta as merged into `main`.

## Contents

- [1. Introduction](#1-introduction)
- [2. Install and first start](#2-install-and-first-start)
- [3. Tour](#3-tour)
- [4. Keys](#4-keys)
- [5. Lazy Terminal](#5-lazy-terminal)
- [6. Everyday tasks](#6-everyday-tasks)
- [7. AI and models](#7-ai-and-models)
- [8. Knowledge, memory and mind](#8-knowledge-memory-and-mind)
- [9. Safety and privacy](#9-safety-and-privacy)
- [10. Settings reference](#10-settings-reference)
- [11. CLI reference](#11-cli-reference)
- [12. Troubleshooting and FAQ](#12-troubleshooting-and-faq)
- [13. MCP and connections](#13-mcp-and-connections)
- [14. Keyboard, mouse and other apps](#14-keyboard-mouse-and-other-apps)
- [15. Examples](#15-examples)
- [Glossary](#glossary)

## 1. Introduction

### What LucyTop is

LucyTop is a control plane for your Mac that lives in the terminal. It shows what your machine is doing, lets you
act on it, and gives you two AI assistants and an AI shell that know your machine. It runs inside tmux, so it is
made of a few terminal panes arranged in three windows: Home, Lucy Control and the Mind window.

It brings together:

- a **live dashboard** of your machine (CPU, memory, GPU, network, Docker, connections, storage, apps, logs);
- **Lazy Terminal**, a real shell that also understands plain English;
- **Lucy** and **Luke**, two AI voices (Claude Code by default) that can read the dashboard and help you;
- **Decisions**, one list of everything waiting on your yes or no;
- a **knowledge library** and **memories**, so the assistants know your machine and remember what matters;
- a **state of mind**, a readable stream of what the assistants are thinking about.

Everything is local. LucyTop runs as your own user. It never needs root, but it doesn't stop you: Lazy is your shell,
so you can do sysadmin work with `sudo` there whenever you choose.

### What LucyTop isn't

- **Not an autopilot.** Nothing an AI writes applies itself. Changes become drafts you approve; commands go into
  your shell prompt and wait for your Enter.
- **Not a cloud service.** Your data stays in a folder on your Mac. The only things that leave it are the requests
  sent to the AI provider you use (Claude by default), and those are masked first where LucyTop builds them.
- **Not something that elevates itself.** LucyTop never runs `sudo` on its own, never asks for Full Disk Access and
  never runs as root. You can: type `sudo …` in Lazy like in any shell (see
  [Sysadmin work and sudo](#sysadmin-work-and-sudo)).
- **Not finished.** This is the beta: Linux, more providers and control of other apps come after it.

### Who it's for

People who live in the terminal and want one place to see and control their machine, with AI help they can trust.
You should be comfortable with a shell and with tmux-style panes. You don't need to know Python.

The beta runs on macOS. Linux support is planned after the beta.

---

### The big ideas

#### The dashboard (Home)

The **Home** window (F2) is a grid of live **tiles**: Compute, Network, Logs, Docker, Connections, and
Storage · Apps. Each shows a few live lines. Press Enter on a tile to **zoom** it to the full grid; press Esc to go
back; press `p` to **pin** a zoom so it stays.

Behind the tiles is the **collector**, one background process per machine that reads everything once and writes it
to a local store. Every view reads the store, so ten views cost the same as one. The collector usually runs as a
login service, so readings are there the moment you open LucyTop.

The **Lucy Control** window (F8) is the other window: a **console** with nine **sections** (Decisions, Running,
Activity, AI, Models·GPU, Context, Knowledge, Settings, Plans) and a **leaf** pane under it that shows the selected
item's document live.

#### Lazy Terminal

**Lazy** (F5) is a real zsh with a helper behind it. Type a normal command (`ls -la`) and it runs at once. Type a
question in plain English ("why is port 5432 busy?") and Lazy answers. Lazy may run a few **read-only checks** from a
fixed list in LucyTop's code to find out, then answer, or **draft a command** for you.

A drafted command is put in your prompt. It runs only when you press Enter. The model never runs anything itself.

Lazy also works on its own, outside LucyTop, as the `lazy` command.

#### Lucy and Luke

LucyTop has two AI **voices**, shown one at a time in the **AI column** on the right of each window:

- **Lucy** (F4) **acts**: execution and control. She reads the dashboard, inspects ports and processes, drafts
  changes, hands shell tasks to Lazy and manages local models.
- **Luke** (F9) **advises**: management, advice and planning. He researches, writes plans and hands steps to Lucy.
  He has LucyTop's tools only, with no shell or file tools.

Both are Claude Code sessions with LucyTop's own tools (an MCP server). Both conversations stay alive; F4 and F9
move them between windows without restarting them. You can talk to either one at any time.

#### Decisions: nothing an AI writes applies itself

Everything waiting on you is one row in **Decisions** (F8, section 0): drafts of settings and prompts, tool requests
from background tasks, model downloads, commands for Lazy, memory proposals, shortcuts, optimizer proposals. Each row
has an icon, a risk word (`safe`, `spends`, `deletes`) and a state.

You approve with `a` and reject with `x`, each after a ⚠ y/n question that repeats exactly what you're deciding.
The status line shows `⚖ n` while decisions wait.

This is a fixed rule: **drafts only, forever.** Lucy and Luke can suggest; you decide. (Two narrow exceptions, both
yours to switch off: automatic memories, and guarded self-modification of the librarian's own memory prompts. See
[Knowledge, memory and mind](#8-knowledge-memory-and-mind).) Commands, memory proposals and
model actions can't be approved through Lucy at all; only you approve them, in Decisions.

#### F12: pause everything

Press **F12** in any LucyTop pane to pause all background AI work. The task queue stops, a running background model
call is cancelled, approved actions wait, Luke's handoffs to Lucy are held, and the librarian stops indexing and model
work. The status line shows `⏸ PAUSED`. Press F12 again to resume.

The collector keeps reading your machine, and Lazy, Lucy and Luke keep working when you talk to them.

Pausing is quick: background model calls are cancelled, approved actions stopped and handoffs held within 2 seconds.

#### The beta soak: a daily audit and the cost per day

Before the beta ends, LucyTop runs three days without changes while you check it once a day. Both commands only read:

- `lucytop --audit` prints PASS or FAIL for each check, with the evidence: every change that was applied has a
  decision behind it (or is one of your own edits, an explicit memory or an automatic memory), no screen froze for more
  than 5 seconds (`ui.freeze_ms`), and the databases pass SQLite's integrity check. Three checks cover the Stacks: no
  kept-local text went to a cloud model, only you wrote in `instructions/`, and only you changed an initiative level.
  A FAIL sets a non-zero exit code.
- `lucytop --tokens --days 3` shows the tokens spent each day by background tasks, Lucy and Luke, and whether each
  number was measured or estimated.

#### Knowledge and memories

The **librarian** is a background process that builds a **library** of what's on your machine: manual pages, app
help, settings files, LucyTop's own docs, and a map of your files (names, sizes and times; never contents, except
summaries of files you use a lot). It answers **recall**: search by meaning and keywords.

**Memories** are short notes in plain words. You make them with `remember <text>` in Lazy, or Lucy and Luke write
them. New experience becomes a memory when you approve it, except small or highly unique items, which are kept
automatically as soft notes you can undo. Memories fade over time unless they're used or
pinned, and **dreaming** tidies them while you're away: merging close ones, splitting mixed ones, archiving faded
ones. When Lucy or Luke forget a memory it is only archived; when **you** forget something, it is erased everywhere,
after a ⚠ that lists every item it takes.

Search by meaning uses a small local model, MiniLM, that runs on your CPU. It downloads only after you say yes.
Without it, recall uses keywords only.

#### The Stacks and initiative

The **Stacks** are LucyTop's library of pages you and the voices keep: books, journals, projects, people, ideas and
more, as Markdown files in a folder, every change a git commit you can undo. **Initiative** sets how much Lucy and Luke
do unasked (0 Quiet to 3 Act light); only you change it. See [The Stacks](#the-stacks) and [Initiative](#initiative).

#### The state of mind and the readable stream of thought

LucyTop keeps a **state of mind**: a graph of things it has seen (processes, ports, containers, files), episodes and
memories, with links between them. Each voice has its own **working memory**, the part of that graph it is focused
on, given to it at every turn.

Lucy and Luke write short notes as they work (**monologues**). You can read all of it as it happens:

```sh
python3 lucytop.py --thoughts --follow
```

This is the **stream of consciousness**. It is never a model's summary; it is the notes, shares, dreaming steps and
statements themselves. Thoughts can use a compact form (`postgres listens_on 5432`) or plain English. Plain English
always works.

Only trusted **facts** can make anything happen: facts come from the collector, an index of the machine, or you.
Everything a voice, a model, a task or a document says is a **hypothesis**.

#### Privacy

- **The never-read list.** A list in LucyTop's code names places the librarian never reads, lists or stores: your
  keys and tokens (`~/.ssh`, `~/.aws`, `.env` files and more), keychains, Mail, Messages, browser profiles, password
  managers and app containers. Settings can add to it but never remove from it.
- **Masking.** Secrets that look like passwords, tokens, API keys and credentials in URLs are replaced with
  `[redacted]` before text is stored in the journal or library, or sent to a model by Lazy or a background task.
- **Local embeddings.** Search by meaning runs on your machine (MiniLM on the CPU). No text is sent anywhere to be
  embedded.
- **What leaves the machine.** Requests to your AI provider. By default that is Claude, through the `claude`
  command. Lazy's requests and background tasks are masked and size-limited. The Lucy and Luke panes are Claude Code
  itself: what Claude Code reads there goes to Anthropic as Claude Code sends it. If you point a role at a local model
  (Ollama, LM Studio, llama.cpp, vLLM), that role's data stays on your machine.

See [Safety and privacy](#9-safety-and-privacy) for the details.

---

Next: [Install and first start](#2-install-and-first-start).

## 2. Install and first start

### Requirements

**Required**

- **macOS** (the beta's platform). Linux support is planned after the beta.
- **Python 3.11 or newer.** The installer looks for python3.14, 3.13, 3.12, 3.11 and python3 on your PATH, then in
  `/opt/homebrew/bin` and `/usr/local/bin`. If none is new enough, it offers `brew install python@3.12` (only when
  Homebrew's folder is yours to write), then a user-space toolchain (see below).
- **tmux.** On your PATH, else `brew install tmux` (asks, default yes), else the user-space toolchain.
- **lsof** (built into macOS), for Connections.
- **curl** (built into macOS), for downloads.
- A terminal at least **100 columns × 30 rows**.

**Python packages** go into a private environment, `<data folder>/venv`: PyYAML and `mcp` (required), and numpy,
onnxruntime and tokenizers (for the knowledge library; without them, recall is keyword-only and memories are off).
About 150 MB in all.

**Optional**

| Item | What it adds |
|---|---|
| Claude Code (`claude`) | Every AI feature by default: Lazy's answers, log summaries, background tasks, Lucy and Luke. Install it from Anthropic and sign in once. |
| Xcode Command Line Tools (`swiftc`) | Two small helpers: which app uses the mic, camera or speaker, and the running-apps list. Install with `xcode-select --install` yourself; LucyTop never runs it. |
| leaf | The Markdown viewer in Lucy Control's leaf pane. Without it the pane uses `less -R`. |
| Docker, Tailscale | Their tile rows and actions. |
| Ollama, LM Studio, llama.cpp, vLLM | Local models (see [AI and models](#7-ai-and-models)). |
| git, man, mandoc, mdfind, mdls, brew | Extra signals for the knowledge library. |

**Disk.** Plan for about 0.45 GB at install (environment ~150 MB, MiniLM ~91 MB, Swift helpers ~212 MB). Stores grow
up to their caps: `state.sqlite3` 2048 MB, `knowledge.sqlite3` 2048 MB, `mind.sqlite3` 256 MB, Lazy's two
databases 256 MB each.

The full list, with sources, versions and hashes, is in `docs/install-dependencies.md`.

### Install

From the LucyTop folder:

```sh
./install.sh --check      # report what would change; changes nothing, downloads nothing
./install.sh              # install, asking at each choice
./install.sh --yes        # install, taking every default
```

The installer **never uses sudo**. It prints one line per step: `✓` nothing to change, `→` changed, `✗` failed.
Running it again is safe; a second run is all `✓`.

Steps, in order:

1. **Preflight**: terminal size and platform.
2. **Tools**: tmux and Python, found or offered. If you have neither a suitable Python nor tmux and Homebrew isn't
   yours to write, it offers the **user-space toolchain**: a pinned micromamba (checked against a pinned sha256) that
   installs Python 3.12, tmux 3.5 and PyYAML from conda-forge into `<data folder>/tools/`. For Linux package
   managers it only prints the `sudo apt …` line for you.
3. **Data folder**: `~/Library/Application Support/LucyTop/Lazy`, private (0700; files 0600).
4. **Private environment**: `<data folder>/venv`, with the Python packages above.
5. **Links**: `lucytop` and `lazy` in `~/.local/bin`. If something else is already there, it asks first (default no;
   never under `--yes`). A replaced file is kept as `<name>.before-lucytop`.
6. **Swift helpers** (if `swiftc` is present).
7. **Collector service**: a login service so readings are always fresh. Asks, default yes.
8. **Claude Code access**: lets your other Claude Code sessions read LucyTop's state. Asks, **default no**; `--yes`
   never turns it on.
9. **LLM providers**: detects `claude`, `codex`, `gemini` and local model servers, read-only.
10. **Knowledge model**: offers to download MiniLM (~90 MB, HTTPS, checked against a pinned sha256). **Default no**,
    so `--yes` never downloads it. You can also say yes later, at first start (below).
11. **Verify**: runs `lazy doctor` and a snapshot, and waits for the collector's first heartbeat.
12. **Record**: writes `<data folder>/install.json`, the list of what the install created.

`--check` ends with a **dependencies** line, then one line per item: `present <version>`, `missing (…)` or
`optional-absent (…)`.

**Example output** (illustrative):

```text
$ ./install.sh --check
✓ preflight  terminal 180x50
✓ tools      tmux 3.5 · python 3.12
→ venv       would create <data folder>/venv
✓ swift      helpers built
→ service    would offer the collector login service (default yes)
✓ access     Claude Code access off
→ model      would offer the knowledge model minilm (download into <data folder>/models/minilm, default no; keyword-only without it)
→ dependencies  missing: numpy, onnxruntime, tokenizers
    PyYAML       present 6.0.x
    leaf         optional-absent (the leaf pane falls back to less -R)
```

### First start

```sh
lucytop          # or: python3 lucytop.py
```

This starts the tmux session (or reattaches to it) and opens **Home**. Lucy Control is built in the background.

#### The initialization recipes

On the first start, the librarian runs the **first baseline**, a set of initialization recipes, in the background,
in this order: machine, manuals, apps, settings, lucytop, files. It runs at low priority, waits for idle time on the
heavy steps (the file map), respects F12, and picks up where it left off after an interruption. It writes its
progress to the stream of thought:

```text
example output
12-14 10:02:11 · librarian · init indexed 412 apps · knowledge
```

See where it is:

```sh
python3 lucytop.py --init
```

Or open F8 → 6 (Knowledge); the **Initialize** row shows whether the baseline is done and the run in hand.

#### The one consent Decision (MiniLM)

If MiniLM isn't installed yet, the first baseline files **one Decision** before it starts: "Initialize: download
MiniLM for search by meaning; macOS may ask for folders". It is a ⬇ model Decision with the risk word `spends`.

```text
F8 → 0 (Decisions)
● ⬇ model  Initialize: download MiniLM for search by meaning; macOS may ask for folders   spends   2m
```

- Approve it (`a`, then `y`) to download MiniLM over HTTPS, checked against its pinned hash. Recall then works by
  meaning.
- Reject it, or leave it, and the baseline runs **keyword-only** and says so in the stream of thought.

Lucy can't approve this one for you; model Decisions are yours alone.

#### The macOS folder prompts

The file map walks your home folder, `/Applications`, `/opt/homebrew` and `/usr/local` (names, sizes and times only).
macOS may ask once whether LucyTop may read **Desktop**, **Documents** and **Downloads**. "Don't Allow" leaves that
folder out; nothing else breaks. LucyTop never asks for Full Disk Access and never runs itself as root.

#### Re-running a recipe

```sh
python3 lucytop.py --init apps      # re-run init.apps (skips what is unchanged)
python3 lucytop.py --init all       # the whole baseline again
```

Or in F8 → 6, select a recipe row under Initialize and press `g` (asks ⚠). See [Everyday tasks](#re-run-the-initialization).

### Claude Code access

This lets your **own** Claude Code sessions, outside LucyTop, read LucyTop's state (read-only).

```sh
python3 lucytop.py --claude-access status   # cli, server, hook: True/False
python3 lucytop.py --claude-access on
python3 lucytop.py --claude-access off
```

`on` registers a user-scope MCP server named `lucytop-plane` (three read-only tools: `brief`, `summary`, `changes`)
and adds one SessionStart hook that prints the machine summary at the start of each session. `off` removes only those
two entries. Without the `claude` command it changes nothing. You can also toggle it in F8 → 1, row **Claude Code
access**, `o` (asks ⚠). See [MCP and connections](#13-mcp-and-connections).

### Upgrading

After `git pull`:

```sh
python3 lucytop.py --upgrade
```

It reinstalls Python packages if they changed, rebuilds changed Swift helpers, restarts the collector and re-creates
missing links. Or F8 → 1, row **Install** (shows the installed and checkout versions), `g` (asks ⚠). Reattach
LucyTop afterwards (`lucytop`).

**An older layout.** If you were running a LucyTop from before the Home grid and console, reattaching upgrades the
layout in place once: the old Dashboard becomes the grid, the old Settings pane becomes the console, the old
"Lucy Claude · Control" pane restarts as Luke (a new conversation), and the other old panes close. Lucy and Lazy are
never restarted while alive.

### Uninstalling

```sh
python3 lucytop.py --uninstall           # remove what install created; keep your data
python3 lucytop.py --uninstall --purge   # also delete the data folder; you must type: delete
```

Uninstall removes only what `install.json` says the install created: the private environment, the toolchain, the
links (putting back what they replaced) and the service (putting back a service that was yours before). Your data
folder stays unless you purge. Purge refuses a symlinked folder, your home folder or above, and a folder that doesn't
look like LucyTop's.

### Troubleshooting the install

| Symptom | What to do |
|---|---|
| "No Python 3.11+" | Answer yes to `brew install python@3.12`, or to the user-space toolchain. Or set `LUCY_PYTHON` to a Python 3.11+. |
| tmux missing and no Homebrew | Answer yes to the user-space toolchain (`./install.sh --user-tools`). |
| `✗ swift` | Install the Command Line Tools (`xcode-select --install`) and run `./install.sh` again. LucyTop works without them; sensors and the app list are reduced. |
| "refusing to change the default collector service from a non-login HOME" | You ran with a different `HOME`. Run from your normal login. |
| `lucytop: command not found` | Add `~/.local/bin` to your PATH, or run `python3 lucytop.py` from the folder. |
| Recall says "keyword search only" | MiniLM isn't installed or the librarian isn't running. Approve the consent Decision, or re-run `./install.sh` and answer y to the model. |

More in [Troubleshooting and FAQ](#12-troubleshooting-and-faq).

## 3. Tour

LucyTop has three **windows**. Each window is made of **panes**. **Home** holds the grid of **tiles**; **Lucy Control**
holds the console with its **sections**. Both have an **AI column** on the right. The **Mind window** (F10) shows the
assistants' state of mind, their stream of thought and the live event bus side by side, with no AI column.

### Home (F2)

```text
┌ Home ─────────────────────────────────────────────────────────┬ Lucy · acts (F4) ─ Luke ─┐
│ ┌ Compute ──────────┐ ┌ Network ──────────┐ ┌ Logs ─────────┐  │                          │
│ │ CPU 23%           │ │ en0 ↑1.2M ↓4.0M   │ │ summary …     │  │  Lucy's Claude Code      │
│ │ RAM est. 61%      │ │ 14 listening      │ │ 12:01 sshd …  │  │  conversation            │
│ │ GPU 8%            │ │ VPN up · Wi-Fi ok │ │ 12:00 kernel …│  │                          │
│ └───────────────────┘ └───────────────────┘ └───────────────┘  │                          │
│ ┌ Docker ───────────┐ ┌ Connections ──────┐ ┌ Storage · Apps┐  │                          │
│ │ 4 up · 1 exited   │ │ cam idle · mic …  │ │ Free 117 GiB  │  │                          │
│ └───────────────────┘ └───────────────────┘ └───────────────┘  │                          │
├ Lazy Terminal ─────────────────────────────────────────────────┤                          │
│ ~/projects ❯ _                                                 │                          │
└────────────────────────────────────────────────────────────────┴──────────────────────────┘
 F1 Help  F2 Home  F3 …  F4 Lucy  F5 …   F8 Ctl  F9 …        host · ⚖ 2 · Lucy idle · Luke idle
```

(Sketch; values are illustrative.)

#### The grid and its tiles

The tiles, in reading order (set in `ui.home.tiles`):

| Tile | Shows (the original overview card) | Zoom (Enter) opens |
|---|---|---|
| **Compute & processes** | CPU, cores, load, RAM, top CPU/RAM processes | the Compute panel and its process views |
| **Machine & versions** | model, chip, RAM, macOS, battery, addresses (serial hidden) | the Machine panel |
| **Network & listeners** | route, gateway, DNS, firewall, adapters, listeners | the Network panel and its tables |
| **Storage & mounts** | capacity, disk I/O, SMART, images, mounts | the Storage panel |
| **Running apps** | the running apps and their state | the Apps panel |
| **Users & services** | account, logins, processes, daemons and user jobs | the Users & services panel |
| **Docker** | engine, containers and their state | the Docker panel and its detail view |
| **Connections** | Wi-Fi, VPN, devices, mic/camera/speaker | the Connections view (F3) |
| **Logs** | the newest log summary and system log lines | the Logs view (F7) |

Every tile reads the store. It shows the last reading and its age (for example `· 40s old` when stale). Nothing in a
tile ever runs a command. A card longer than its tile ends with `+N more`: the mouse wheel over it scrolls it.

**Move** between tiles with the arrow keys or Tab, or click a tile. **Zoom** with Enter, a double click, or a click on
the tile's `▸` title: it opens the original overview on that panel, with all its keys and detail views. **Back** with
Esc or `q`. **Pin** a zoom with `p`, so a refresh (F6) or a click elsewhere keeps it. **Hold** (freeze refresh) with Space.
`D` opens the classic dashboard (every panel), `M` the Monitor (ports, processes, services, report), `I` the Inspector on
the selected tile, `H` the process tree. In the Inspector, `t` stops (SIGTERM) and `K` kills (SIGKILL) the selected
process; each asks `⚠ … y/n` first. The footer's buttons do the same as their keys when clicked.
**Ask Lucy** about a tile with `?`: it types "about the compute tile: " into Lucy's input, without Enter, for you to
finish.

Example: zoom and pin Compute.

```text
you press:  ← → (to Compute), Enter, p
you see:    the process tables full size, and "pinned: a refresh or a click keeps this zoom"
next:       F6 returns to the grid view but the pinned zoom stays; p again unpins
```

On a narrow terminal, tiles stack in one column, then fall back to one line each. The grid and the shell are never
removed.

#### The Inspector (`/`)

Press `/` on Home to open the **Inspector** (the explorer), a linked index of processes, apps, users, services,
ports, dependencies, connections and paths. Type a search; it understands `pid:`, `app:`, `user:`, `service:`,
`port:`, `dep:`, `connection:`, `path:` and `state:` prefixes, or plain words.

```text
you type:   /  port:5432
you see:    the process listening on 5432, its app, user, parent and open connections
next:       Enter follows a link; Esc goes back
```

The same index answers from the shell: `python3 lucytop.py --inspect port:5432`.

#### The Connections view (F3)

F3 zooms the Connections tile from anywhere. Groups: Wi-Fi, Wired, VPN, Tailscale, Telemetry, Microphone, Camera,
Speaker, Screen, Listening, Bluetooth, Input, Displays, Audio, USB, Thunderbolt, Outbound. Quiet rows (paired,
offline…) are hidden until you press `a` (show all).

Keys: Up/Down or `j`/`k` move, Enter shows a row's details, `e` expands, `r` refreshes, `q` or Esc goes back. In a
row's details, letter keys run actions, each after a y/n question: `t` stop process, `k` force kill, `w` Wi-Fi on/off,
`v` VPN connect/disconnect, `u` Tailscale up/down, `c` copy details. An action re-reads the live state first; if it
changed you see "Changed since last reading — refreshed" and nothing happens.

More in [MCP and connections](#the-connections-view-f3-1).

#### The Logs view (F7)

F7 zooms the Logs tile. It has three panels: **Summary state**, **Live summary** (the newest log summaries with
their history) and **Live stream** (the system log as it arrives). Tab moves between panels, arrows scroll, Enter
shows details, Space holds, `q` goes back.

The **log summary** is a background task. The collector reads the system log and publishes batches; the
`log_summary` task (Claude haiku by default) summarises them, at most once every 5 minutes, and skips a batch with no
new line (the novelty gate). The tile's state line says `unchanged`, `paused`, or `Summary unavailable — <reason>`.

```text
example output (Logs tile)
summary 12:05 · 2 items · FAIL: backupd could not reach the destination volume
12:05:31 kernel  …
12:05:30 backupd …
```

### Lazy Terminal (F5)

Lazy runs full width under the grid, in one compact pane (about nine rows, `ui.layout.lazy_rows`). It's a real
zsh. Its one-line **header** sits on the pane's border: the slot, Lazy's state (`ready`, `answering…`, `review the
draft`, `Lazy asked you`) and the keys that matter now. The pane **grows** while Lazy answers, asks you something or
a drafted command waits for review, then shrinks back; Lazy's plan and checks show on its busy line and its answer
inline. **Alt-z** (`ui.lazy.zoom_key`), or F5 pressed while you're in Lazy, zooms it to the whole window and back.
F5 focuses Lazy; F1 in Lazy shows its keys. The old banner and Activity Feed panes are optional
(`ui.lazy.companions`, off by default); Ctrl-L shows the whole activity log either way.

```text
you type:   why is port 5432 busy?
you see:    Lazy plans, runs a couple of read-only checks (listeners, processes), then answers:
            "postgres (pid 812) listens on 5432; started by Homebrew services."
next:       type another line; Ctrl-G forgets the conversation
```

Everything Lazy can do (the shell, questions, drafted commands, the router's rules, its checks, what it sees, its
keys and commands) is in the [Lazy Terminal](#5-lazy-terminal) chapter.

### The AI column: Lucy (F4) and Luke (F9)

Each window's right-hand column shows one **voice**. By default Home shows **Lucy** and Lucy Control shows **Luke**.

- **F4** brings Lucy into the column of the window you're on; Luke moves to the other window.
- **F9** does the same for Luke.
- Pressing the shown voice's key again returns focus to the pane you were in.
- A click on the column's title swaps the voices.

Nothing restarts: each is the same conversation on both windows. The title says who's showing (`Lucy · acts` or
`Luke · plans`) and the other voice's state: `busy`, or `●` when a handoff waits for Lucy or a result for Luke.

```text
you press:  F9 (on Home)
you see:    the column title becomes "Luke · plans", and Lucy moves to Lucy Control's column
next:       F9 again returns focus to the pane you were in before
```

### Lucy Control (F8)

```text
┌ Lucy Control ─────────────────────────────────────────────────┬ Luke · plans (F9) ─ Lucy ──┐
│ 0 Decisions  2 │ ● ✎ draft   setting floor_seconds  safe  1m  │                            │
│ 1 Running      │   ⬇ model   pull llama3.1         spends ◷4m │                            │
│ 2 Activity     │                                              │                            │
│ 3 AI           ├──────────────────────────────────────────────┤                            │
│ 4 Models·GPU   │ leaf: the selected row's document, live       │                            │
│ 5 Context      │ (a draft's diff, a prompt, a plan …)          │                            │
│ 6 Knowledge    │ e edits here · w opens a new terminal window  │                            │
│ 7 Settings     │                                              │                            │
│ 8 Plans        │                                              │                            │
│ 9 Stacks       │                                              │                            │
└────────────────┴──────────────────────────────────────────────┴────────────────────────────┘
```

(Sketch.)

The **console** lists the sections on the left and the selected section's rows on the right. The **leaf pane** under
it follows the selected row and shows its document live. Digits `0`–`9` switch sections. Up/Down select a row. Enter
opens it in the leaf. `e` edits it there. `w` opens it in a new terminal window. `/` filters rows as you type.
Anything destructive asks `⚠ … y/n?` first.

F8 opens on **Decisions** while decisions wait; otherwise on the section you used last.

#### 0 · Decisions

Everything waiting on you, newest first, then the last closed ones. Each row:
`<state> <icon> <kind>  <title>  <risk>  <age / ◷ expiry>`.

| Icon | Kind | Meaning |
|---|---|---|
| ✎ | draft | a change to a prompt, setting, spec, recipe or file |
| ⚙ | tool | a background task asks for a tool it wasn't granted |
| ⬇ | model | download, delete, load or stop a model or server |
| ▶ | command | a command for Lazy (it runs on your Enter in Lazy) |
| ↺ | rollback | undo a change |
| ★ | shortcut | a tool chain becoming a shortcut |
| ◆ | optimizer | a Lazy optimizer proposal |
| ✦ | memory | a proposed memory |

Risk words: `safe` (green), `spends` (yellow: model calls, downloads, disk), `deletes` (red). States: `●` new,
`◷ 4m` expiring soon, `⊘ stale` (the target changed; can't be approved), `✓` approved, `▸` running, `✓ done`,
`✗` rejected or failed. If your terminal can't show these glyphs, set `ui.ascii_icons` (letters instead).

Keys: `a` approve, `x` reject (each ⚠ repeating id, kind, title, risk and `h:` tag), `e` edit a draft before
approving, `?` ask Lucy about the row. `A` (always allow) is refused in the beta. An undecided action expires after an
hour (`actions.ttl_seconds`).

Example: approve a draft.

```text
you press:  F8, 0, ↓ (to the ✎ draft), look at the diff in the leaf, a
you see:    ⚠ y/n? Approve #41 draft "setting collector.floor_seconds" safe h:3f9a…?   Y yes · any other key cancels
you press:  y
next:       the setting is saved as a new version; the row moves to the closed list as ✓ done
```

#### 1 · Running

Every background process, under a header with LucyTop's own CPU, memory and store size, and a `⏸ PAUSED` banner
when paused. Rows: the collector, the librarian, the task runner and one row per task, the event bus, the journal,
model servers, then Summary, Store, Claude Code access, Install and Pause, then **Services** (one row per
third-party launchd agent or daemon; see "Starting and stopping services" below).

| Row | Keys |
|---|---|
| a task | `g` run now (⚠); `o` on/off |
| Task runner | `o` tasks on/off |
| Summary | `g` rebuild the state summary |
| Store | `g` run the retention pass now (⚠); the **compact** row under it, `g` compacts the file (VACUUM, ⚠) |
| Journal | Enter opens the timeline in the leaf; `o` stops or starts recording (⚠) |
| Event bus | Enter opens the live event feed (the Mind window's Bus pane) in the leaf |
| Claude Code access | `o` on/off (⚠) |
| Install | `g` upgrade (⚠); shows installed vs checkout version |
| Pause | `o` toggles the pause (same as F12) |
| Initiative · Lucy / Luke | `=` sets the level (0 Quiet, 1 Notice, 2 Suggest, 3 Act light), `o` turns it off or back on (each ⚠); Enter shows the level, today's nudges and acts and the budget |
| a service | `O` start, `X` stop, `E` restart (⚠) |

##### Starting and stopping services

LucyTop can start, stop and restart launchd services. You can do it in three places: the Services rows here, the
services view (Users & services zoom: `n`/`b` selects a job; Monitor `M`, view `3`: the selected row), or a Decision
that Lucy or Luke filed. Press `O` to start, `X` to stop or `E` to restart. Each one asks ⚠ y/n first, and the
question names the label, the domain and what will run.

- **Re-check:** right before acting, LucyTop reads the service live with `launchctl print`. If it's gone, or isn't in
  the state you saw, nothing runs. You see "Changed since last reading — refreshed".
- **Your agents (`gui/<uid>`):** LucyTop runs the fixed line itself: `launchctl kickstart -k` (restart), `bootout`
  (stop) or `bootstrap` (start). A start needs the agent's plist in `~/Library/LaunchAgents`, owned by you.
- **System daemons:** these need root, and LucyTop never uses sudo. It types the exact `sudo launchctl …` line into
  Lazy without Enter. You run it there.
- **Never touched:** launchd, WindowServer, loginwindow, securityd, opendirectoryd, coreservicesd, mds and other core
  services are refused before the ⚠. So is LucyTop's own collector, which has its own row.
  `services.never_touch_extra` can add labels to the list, never remove them.
- **Voices:** Lucy and Luke only propose (`service_control`). You approve in Decisions, and then the same re-check
  runs. They can never press `O`, `X` or `E`.

Every act is journaled and published as the `service.action` event.

```text
example output (Store row)
Store  412 MB used of 2048 MB · biggest: history 180 MB, changes 90 MB · last pass 14:02 · data folder 1.1 GB of 3072 MB
  compact
```

#### 2 · Activity

The journal timeline, one row per **episode** (a Lazy request, a Lucy turn, a collector change…), newest first, with
its entries under it. Enter opens the episode in the leaf. Everything is masked.

#### 3 · AI

One row per role (lucy, luke, lazy, classify, summary, optimizer, librarian) with its provider and model, fallbacks,
and whether it's ready or why not. Then the providers (availability, billing, 24 h usage), the newest calls, the
**model tiers** (each task profile, its model and the tasks using it) and the **novelty gate** (calls and skips today
per gated task). Enter shows a role's prompt or a profile's context preview. `=` on a profile row sets its model.

#### 4 · Models·GPU

Local model servers with their models, then the GPU and memory against the load threshold. `g` loads and `s` unloads
the selected model, `o` starts or stops the selected server. Each asks ⚠. See [AI and models](#7-ai-and-models).

#### 5 · Context

The shared prompts, the summary spec and the runbook, with their layers and versions. Enter shows the effective
text, `d` the diff from the repo text to yours, `v` lists versions under the row, `u` on a version restores it (on a
prompt with your override: back to the repo text), `e` edits a copy that is saved when it settles.

#### 6 · Knowledge

The librarian and what it knows:

- **Librarian**: alive, model (or "keyword only: <reason>"), vectors, `awake` / `dreaming: <step>` / `waiting for
  idle`, queue. `o` on/off (⚠), `g` re-checks every indexer (⚠). One "needs access to <folder>" line per folder
  macOS refused.
- One row per **indexer** (docs, last run, errors): `g` re-checks it (⚠).
- **Initialize**: the first baseline (done, the run in hand, the MiniLM consent Decision); one row per recipe.
  `g` runs it (⚠); Enter shows the recipe.
- **Mind**: nodes, open edges, each voice's working set, monologue entries today, hypotheses against their cap,
  ideas open, reflections and labels today, the anticipation hit rate. Enter shows the mind in the leaf.
- **Norms**: jobs with a norm. Enter lists them.
- **Thoughts**: Enter shows the stream of consciousness for the last 24 h.
- **Memories**: active and pinned counts; Enter lists them. One row per open "remember this?" ask; `x` dismisses it (⚠).
- **Spaces**: `fast` (always on) and `long` (off until a model Decision turns it on), then one **route** row per
  kind of item; `=` sets which space a kind lives in, and the librarian files the model Decision that re-embeds it.
- **Mind window**: open or closed; Enter opens it (same as F10). See [The Mind window](#the-mind-window-f10).
- **New automatic memories**: those kept without a Decision in the last 24 h, one row each (`✦ small` or
  `✦ unique`). `p` pins one; `F` forgets it (⚠, erased everywhere); Enter lists them.
- **Self-modification**: enabled or FROZEN, the trial in progress, the last promotion; `o` freezes or unfreezes (⚠),
  Enter shows the versions with diffs. Under it, one row per changed name (`r` reverts its newest version, ⚠) and
  per recent checkpoint (`R` restores it, ⚠). These rows are yours only; Lucy can't operate them.

#### 7 · Settings

Every setting you may change, with its value. `/` filters (type part of the name), `=` sets the selected value,
Enter shows its whole file in the leaf, `e` edits that file there (saved all or nothing), `u` undoes the last change
(⚠). Rows marked `[restart]` apply when the process that reads them restarts. See [Settings reference](#10-settings-reference).

#### 8 · Plans

Luke's plans (Markdown files in `<data folder>/plans/`) with each step's state (waiting, handed, running, done,
failed), then the project's design docs and plans. The leaf shows the selected plan.

#### 9 · Stacks

The Stacks folder and its page count, the recent changes (who, what, when), then the pages of each stack. Enter on a
change shows its diff; Enter on a page shows it with its fixed text marked, its members (a set), and what refers to
it ("Referenced by", "In sets"). `e` edits the page in your editor, `/` finds a page, `L` adds it to a new set, `r`
reverts the selected change and `F` archives the page (each ⚠; nothing is deleted, an archived page moves to
`archive/`). Every write here is yours. Lucy and Luke read `people/` pages to learn your
preferences and the preferences of the people you work with; they only add notes there. See [The Stacks](#the-stacks).

### The Mind window (F10)

Press **F10** to watch LucyTop think. The Mind window (`main:Mind`) is one view: a line per voice on top, then three
panes, **Attention**, **Thinking** and **Happening**, left to right:

```text
● Lucy · now: data volume · 11 in mind · thought 0s ago
● Luke · now: the data volume is filling up · 8 in mind · thought 2m ago
─ ATTENTION · Lucy ────────────────│─ THINKING ───────────────────────────────│─ HAPPENING ───────────────────
Right now Lucy is focused on       │18:35 You       the data volume is filling│18:35 Collector storage: the
  • Now: data volume               │                up: what should we clean? │      data volume grew 38 GB
                                   │18:35 Lucy      Most of it is ~/Library/  │18:35 Librarian agreed on
In mind · 8 of 11                  │                Logs and local snapshots. │      quiet-logs
  ● ▲ ~/Library/Logs               │    18:35 Luke      Logs first is the     │
  ○ ▲ snapshots grew last March    │                    smallest change.      │
Ideas (unconfirmed)                │18:35 Librarian ✓ agreed: quiet-logs      │
  ◌ the logs grew after the update │                                          │
Say to everyone › > to type · @lucy or @luke for one · ? about the selected line · approve #N asks ⚠ first
 Tab next pane  > say  Enter open  f focus  + keep  - let go  m graph  / filter  z zoom  V voice  T Calm  F1 help
```

(Sketch; values are illustrative.)

**The header**: one line per voice, Lucy then Luke. The dot is the voice's presence, moved by its turns on the bus
(`●` idle, `◉` thinking, `○` not running). **now:** is what the voice is focused on (`mind.now`): the owner's latest
line to it wins at once, otherwise the thing most active in its mind replaces the old focus only when clearly ahead. The
same words show on the status line ("Lucy: data volume · Luke: idle", a click opens this window) and at the end of an AI
column's title. Click a voice's line (or press `V`) to show that voice in Attention.

| Pane | Shows |
|---|---|
| **Attention** | the voice's focus card: **Right now … focused on** (its now and the open focuses), **In mind n of m** with a mark per kind and ▲ rising / ▼ fading, **Ideas (unconfirmed)** with evidence for and against, concepts, **Brought back** (memories recalled) and what was recently set aside. `m` turns it into the graph (below). |
| **Thinking** | the stream of thought as a dialogue: You, Lucy (flush left), Luke (indented) and the Librarian (dim), each line a plain sentence, repeats folded `× n`. Enter opens a line whole. |
| **Happening** | what the machine and the voices did, one sentence each: the Collector's summaries, the voices' acts (▸), what waits on you (⚖). `T` shows the raw events. |

The legend (first open, and F1) names the marks: `●` a fact the machine reported, `○` a memory, `▤` a page, `◌` an
idea (unconfirmed), `◆` a concept, `▲` rising, `▼` fading, `◎` the focus. Below `ui.mind_window.stack_cols` columns the
panes stack; below `one_pane_cols` one pane shows with the others as tabs in its title, and **Tab** moves to the next.

**The graph** (`m` in Attention; again: back to the card). The voice's attention drawn in box lines: the focus `◎` in
the middle, what is in mind in rings around it by link distance. Solid lines are facts and structure; dashed (`┄ ┆`)
lines are similarity or unconfirmed ideas. Brighter means more active. Click a node to select it (twice or Enter: its
card) and use `f` `+` `-` `?` on it as on a card line; click an edge to read its statement ("~/Library/Logs part of data
volume"). A graph too big to draw (`mind.graph_max_draw`) or that can't be placed shows as a list. `z` zooms it, `w`
(⧉ Mermaid) opens the Mermaid export.

**Steering** (on the selected line or node): `f` focus the voice on it, `+` keep it in mind, `-` let it go, `C`/`W`
confirm an idea or call it wrong, `S` ignore this kind of thing for this voice. Each is your act: a "You" line in the
voice's stream that its next turn honours. Nothing is deleted.

**The group chat** ("Say to everyone ›", `>` or a click). Your line goes as "[the owner]: …" (start it with `@lucy`
or `@luke` for one), delivered when the pane is free, never while you type there or under F12.

- **Conversations.** LucyTop files each line in a conversation by what it means: with a live conversation close in
  meaning first, else with your latest one if it had a line in the last two minutes, else as a new one (named by
  its first words, shown as `#name` in Thinking). Your line reaches the voices of its conversation (a new one: both).
  If a new line could belong to more than one, the voice just answers when it clearly stands on its own and asks you
  once which you meant only if it can't tell. Filed wrong? Select your line in Thinking and press `J`: it becomes a
  conversation of its own.
- **Marks.** When your line sets a standing rule or says a voice got something wrong, the voice marks it with
  `rule: yes` or `corrected: …`, without asking you each time. A rule keeps your exact words; a correction marks only
  the voice's own earlier line. Each mark shows in Thinking; select it and press `U` to undo it.
- **Agreeing.** In a conversation with both voices each reply reaches the other as a proposal, marked as data. A voice
  speaks only when it has something to add. A voice states a plan with `plan: <id> …`; the **other** voice agrees with
  `agree: <id> because: … but: …` (Thinking shows both lines under the voice's sentence), and then `✓ agreed: <id>`
  (Luke then saves and hands off the plan). Settle it any time with `go`, `go lucy` or `go <plan>`. A voice can't
  agree to its own plan. When the day's voice lines (`chat.per_day`) run out, the conversation ends with both views
  and Luke is asked to close it.
- **Going in circles.** When a conversation's last three exchanges add no new concrete detail (numbers, names, paths)
  and the replies are alike, Luke gets them once with the question "is this getting anywhere?". It's only a hint:
  nothing closes unless he says `done: …` or `open: …`.
- `approve #N` / `reject #N` typed there shows the same ⚠ card as Decisions; only your y decides. `forget <what>`
  there finds what matches and shows a ⚠ list of everything it would erase.

**Confidence**: a voice may end an answer with `confidence: low|medium|high` (or 0..1). Its stream line keeps the
level; a low one, a disagreement or a surprise shows the reply's first paragraph instead of one sentence, with a
reminder to recall or ask before acting. Knowledge's Signals row (F8 → 6) tracks how well the voices' confidence matched how
their acts turned out.

**Keys** (scope `ui.keys.mind`; F1 shows them):

| Key | Does |
|---|---|
| Tab | the next pane |
| ↑ ↓ PgUp PgDn Home End, click | select a line |
| Enter | open the selected line whole (a node: its card) |
| `f` `+` `-` `C` `W` `S` | steer (above) |
| `>` `?` | type a line to everyone; ask about the selected line |
| `J` | Thinking: move your selected line into a conversation of its own |
| `U` | Thinking: undo a voice's mark (`rule: yes`, `corrected: …`) |
| `m` | Attention: the graph; again: the card |
| `i` | every machine fact (the Mind pane) |
| `V` | the other voice |
| `T` | the detail dial: Calm, Normal, Everything (raw lines and internals) |
| `/` | filter text in every pane |
| `z` `c` `w` | zoom this pane, close it, pop it out (⧉) |

```text
you press:  F10
you see:    Lucy's line "now: data volume", her card with ~/Library/Logs rising
you press:  >  and type  what should we clean first?  Enter
you see:    "You" in Thinking; Lucy answers with plan: quiet-logs, Luke with agree: quiet-logs because: … but: …
            and "✓ agreed: quiet-logs"
you press:  m
you see:    the graph: ◎ data volume in the middle, ~/Library/Logs and local snapshots linked to it
you click:  ~/Library/Logs, press  f
you see:    Lucy's now becomes ~/Library/Logs; a "You" line in her stream
```

You can also open it from F8 → 6 (**Mind window** row, Enter) or with `lucytop --mind-window`; `lucytop --mind show`
prints each voice's Attention card. In Lucy Control, F8 → 1 → **Event bus**, Enter, shows the live bus feed in the leaf
pane. The Mind window is for you to watch and steer: Lucy can read its panes (`read_pane("mind" | "thoughts" |
"bus")`) but can't press keys or click there, and her lines never decide anything.

### The status line

The bottom line of every window. F-key tabs on the left; on the right:

```text
host · ⚖ 2 · tasks 1▸ 0… · Lucy idle · Luke busy · ⏸ PAUSED
```

| Mark | Meaning |
|---|---|
| `⚖ n` | n Decisions wait. Yellow when one expires soon, red when a `deletes` item waits. Click it to open Decisions. |
| `tasks 1▸ 0…` | task runs running ▸ and queued … (shown only when there are some) |
| `Lucy idle` / `Luke busy` | each voice's state |
| `⏸ PAUSED` | F12 pause is on |

### F1 help

F1 shows the keys for the view you're in (Home or Lucy Control), then the F-keys and the ⚠ rule, and a few lines on
how that view works. In Lucy Control one of them is on the Stacks (section 9) and the Initiative rows: every Stacks
change is a commit you can revert, nothing is deleted, `people/` pages are where the voices learn preferences, and only you set
initiative. In Lazy it opens a popup with Lazy's keys; elsewhere the same table in a popup. It reflects any
keys you remapped.

Guidance on screen: on Home a **first-steps strip** under the header lists what to do first (approve Initialize in F8
Decisions, F1, F8 Decisions, F10 Mind); its ✕ button or `G` hides it (remembered; `G` shows it again). A dim line over
Home's footer says what the selected tile does, and one over Lucy Control's footer what the selected row does. An
empty list says what will show there and how. What can be clicked looks alike everywhere: a `▸` title opens, the
selected tile or row is highlighted, a reversed button presses its key; plain or dim text does nothing.

---

Next: [Keys](#4-keys).

## 4. Keys

LucyTop has **one key grammar**: the same key means the same thing on Home and in Lucy Control. The table lives in
`config/lucytop.yaml` under `ui.keys` (scopes `common`, `home`, `control`, `fkeys`), and LucyTop checks it for
collisions when it starts. F1 always shows the current table, including any keys you remapped.

Some things stay in code and can't be remapped: the ⚠ answer (`y` or `Y` confirms; any other key cancels), which
verbs ask ⚠ first, and `Q` (quit). `y`, `n` and `Q` can never be bound to a verb.

### F-keys (every window)

Source: `ui.keys.fkeys`. These are tmux root keys, so they work in any LucyTop pane.

| Key | Does |
|---|---|
| F1 | Help: the key table for this view |
| F2 | Home |
| F3 | Home, with the Connections tile zoomed |
| F4 | Lucy in this window's AI column (again: back to where you were) |
| F5 | Lazy Terminal |
| F6 | The grid (a pinned zoom stays) |
| F7 | Home, with the Logs tile zoomed |
| F8 | Lucy Control (opens on Decisions while decisions wait) |
| F9 | Luke in this window's AI column (again: back to where you were) |
| F10 | The Mind window: each voice's attention and focus, the stream of thought with the group chat, what happened (see [The Mind window](#the-mind-window-f10)) |
| F12 | Pause / resume all background AI work (`ui.pause_key`: F11 or F12) |

### Common keys (Home and Lucy Control)

Source: `ui.keys.common`. ⚠ = asks y/n first.

| Key | Verb | Meaning |
|---|---|---|
| Enter | open | open a row, zoom a tile |
| Esc, q | back | back, unzoom |
| e | edit | edit (in the leaf pane) |
| = | set | set a value (opens an input line, prefilled) |
| o | toggle | on / off (turning something off asks ⚠ where it matters) |
| g | run | run / test / load ⚠ |
| s | stop | stop / unload ⚠ |
| a | approve | approve ⚠ |
| A | always_allow | always allow this kind ⚠ (refused in the beta) |
| x | reject | reject ⚠ |
| d | diff | diff |
| v | versions | list versions |
| u | undo | undo (restore a version) ⚠ |
| / | find | find (Home: the Inspector; Lucy Control: filter rows) |
| ? | ask | ask Lucy about this (types "about …: " into her input, no Enter) |
| Space | hold | hold (freeze refresh) |
| w | window | open in a new terminal window |
| O, X, E | start_service, stop_service, restart_service | start, stop, restart the selected launchd service ⚠ (the services view, Running's Services rows; never from a voice) |

### Home only

Source: `ui.keys.home`.

| Key | Meaning |
|---|---|
| p | pin a zoomed tile (a refresh or a click keeps it) |
| arrows, Tab | move between tiles |
| Up/Down, PageUp/PageDown | scroll a zoomed tile |

### Lucy Control only

Source: `ui.keys.control`.

| Key | Meaning |
|---|---|
| 0–9 | switch section: 0 Decisions, 1 Running, 2 Activity, 3 AI, 4 Models·GPU, 5 Context, 6 Knowledge, 7 Settings, 8 Plans, 9 Stacks |
| Up/Down | select a row (the leaf pane follows it) |
| `p` | pin a memory (a New automatic memories row) |
| `F` | forget a memory ⚠ (a New automatic memories row; erased everywhere) |
| `r` | revert a self-modified name's newest version ⚠ (Self-modification rows) |
| `c` | restore a self-modification checkpoint ⚠ (Self-modification rows) |

In the input line that `=` and `/` open: Enter saves (or keeps the filter), Esc cancels (or clears the filter).

### Keys per section

| Section | Keys |
|---|---|
| 0 Decisions | `a` approve ⚠, `x` reject ⚠, `e` edit a draft, `?` ask Lucy, Enter detail |
| 1 Running | `g` run now / rebuild / prune / compact / upgrade ⚠, `o` on/off, Enter open a view |
| 2 Activity | Enter opens the episode |
| 3 AI | Enter prompt or context preview, `=` set a profile's model |
| 4 Models·GPU | `g` load ⚠, `s` unload ⚠ (model rows); `o` start/stop ⚠ (server rows) |
| 5 Context | Enter effective text, `d` diff, `v` versions, `u` restore ⚠, `e` edit |
| 6 Knowledge | `o` librarian on/off ⚠, `g` re-check / run a recipe ⚠, `x` dismiss an ask ⚠, `=` set a route, `p` pin / `F` forget ⚠ an automatic memory, `o` freeze/unfreeze ⚠, `r` revert ⚠, `R` restore ⚠ (Self-modification), Enter details |
| 7 Settings | `=` set, `e` edit the file, `u` undo ⚠, `/` find, Enter view the file |
| 8 Plans | Enter view, `w` new window |

### Views opened from a tile

These older views have their own keys.

**Connections (F3)**: Up/Down or `j`/`k`, Enter details, `a` show all rows, `e` expand, `r` refresh, `q`/Esc back.
In a row's details: `t` stop process, `k` force kill, `w` Wi-Fi, `v` VPN, `u` Tailscale, `c` copy; each asks y/n.

**Logs (F7)**: Tab moves between Summary state, Live summary and Live stream; arrows scroll; Enter details; Space
holds; `q` back.

**Inspector (`/` on Home)**: type a query (`pid:`, `app:`, `user:`, `service:`, `port:`, `dep:`, `connection:`,
`path:`, `state:` or words); arrows or `j`/`k` move; Enter follows a link; Esc goes back.

### Lazy Terminal

| Key or line | Does |
|---|---|
| a normal command | runs at once |
| a plain-English line | goes to Lazy |
| `? <anything>` | always goes to Lazy |
| `?? <task>` | Lazy writes a command into your prompt for you to edit |
| Enter on a drafted command | runs it |
| Alt-Enter | runs the line exactly as typed |
| Ctrl-T | add advice while Lazy works |
| Ctrl-L | activity feed |
| Ctrl-G | forget the conversation (or drop a pending question) |
| Ctrl-R | search history |
| `remember <text>`, `forget <id>` | memories (see [Everyday tasks](#remember-pin-and-forget)) |
| `lazy help` | the in-shell list |

The full list, with examples, is in [Lazy Terminal](#keys).

### Mouse

- A click on a tile or a row selects it; a second click within 400 ms (`ui.mouse.double_click_ms`) zooms the tile or
  opens the row.
- A click on a section name opens it.
- A click on `⚖ n` in the status line opens Decisions.
- A click on an AI column's title swaps the voice.
- The wheel scrolls what's under the pointer.

### Example: remap a key

```text
you press:  F8, 7, /  ui.keys.common  Enter
you see:    the row lucytop.yaml:ui.keys.common with its mapping
you press:  e   (edit the file in the leaf), change  w: window  to  W: window, save
next:       the save is checked; the views pick it up on their next read, and F1 shows W for
            "open in a new terminal window"
```

A binding for `y`, `n` or `Q`, or to a verb that doesn't exist, is refused when you save it. If two keys in one
scope collide, the views say so and fall back to the shipped keys for that scope.

## 5. Lazy Terminal

Lazy Terminal ("Lazy") is your shell, with an assistant built in. It's a real interactive zsh: your `~/.zshrc`, your
aliases, your history, your prompt habits. You can use it as a normal shell all day. The difference: you can also
type what you want in plain English, and Lazy answers, investigates, or writes the command for you to run.

In LucyTop it's the pane under the grid (**F5**). On its own it's the `lazy` command.

**The one rule:** Lazy never runs anything you didn't approve. Your own commands run because you typed them. A command
Lazy writes lands in your prompt, and runs only when you press Enter on it.

### Three ways to use it

#### 1. As a shell

Type commands as usual. They run at once, exactly as typed.

```text
you@host ~ % ls -la
you@host ~ % git status
you@host ~ % docker compose up -d
```

Pipes, redirects, variables, loops, scripts and full-screen programs (vim, top, less) all work: it's zsh. Lines that
start with `lazy`, and `exit`/`logout`, are always the shell's own.

#### 2. Ask a question in plain English

Type the question. Lazy looks, using read-only checks, and answers in the terminal.

```text
you@host ~ % why is port 5432 busy?
Lazy · 'why' is not a command
Ask  why is port 5432 busy?
⠹  Checking listeners  3s   ^C cancel  ^T advice
postgres (pid 812) is listening on 127.0.0.1:5432. It was started by Homebrew services.
```

(Example output.) More questions you can ask:

```text
what's using the most memory?
which wifi network am I on and what's my IP?
is docker running? which containers are up?
how full are my disks?
what changed in /etc/hosts?        ← Lazy can't read files itself; it offers a command to show it
```

#### 3. Ask for a command

Start with `??`, or just say it ("how do I…", "command to…", "give me the command…", "write me a command…",
"one-liner…", "syntax for…"). Lazy writes **one** command into your prompt.

```text
you@host ~ % ?? find files over 1 GB in my home folder
Write · ?? prefix
Ask  find files over 1 GB in my home folder
Review ~ % find ~ -type f -size +1G 2>/dev/null
```

The prompt turns yellow and says **Review**. Now:

- **Enter** runs it.
- Edit it first if you want; it's your normal command line.
- **Ctrl-C** drops it. Nothing ran.

To stop you from running a draft by accident, Enter in the first moment after it appears only says "Review first,
then press Enter." (`lazy.approve_delay`, 0.35 s), and keys you typed while Lazy was working are thrown away.

#### Then keep going

Lazy remembers the conversation, so follow-ups just work:

```text
you@host ~ % what's listening on port 8080?
node (pid 4411) is listening on *:8080, started from ~/work/shop.
you@host ~ % stop it
Review ~ % kill -TERM 4411
```

It also sees the output of your recent commands, so you can run something and then ask about it:

```text
you@host ~/work/shop % npm test
… 3 failing …
you@host ~/work/shop % why did that fail?
The three failures come from the same cause: the tests expect DATABASE_URL, which isn't set in this shell. …
```

### How Lazy decides what a line is

Each line you press Enter on is sorted **locally and instantly**, with no model call, into one of these:

| Route | What happens | Typical lines |
|---|---|---|
| **run** | zsh runs it as typed | `ls -la`, `git log --oneline \| head`, `cd ~/work`, `make` |
| **ask** | Lazy answers or investigates | `why is my fan loud?`, `what's using port 3000`, `explain the last error` |
| **write** | Lazy drafts a command for review | `?? …`, `how do I list open files for a pid`, `command to flush DNS` |
| **memory** | kept as a memory at once, no model | `remember …`, `forget …` |
| **unsure** | a small classifier decides (run or ask) | lines that mix command syntax and English |

The rules, in order:

1. `??` at the start → **write**. `?` at the start → **ask**. These always win.
2. `remember <text>` and `forget <id or words>` → **memory**, unless you have a real command with that name, or you're
   answering Lazy.
3. Right after a conversation (within 15 minutes), short replies are **replies**, never commands: `yes`, `no`, `ok`,
   `do it`, `go ahead`, `the first one`, `both`, `again`, `retry`, `more`, `cancel` and similar.
4. Phrases that ask for a command ("how do I", "how to", "what's the command", "command to", "give me the command",
   "write me a command", "one-liner", "syntax for") → **write**.
5. A first word that isn't a command, alias, function or path → **ask** ("'why' is not a command").
6. A line that isn't valid zsh → **ask**.
7. A line that starts with a question word (how, what, why, where, when, who, can, should, is, does, explain, tell,
   show…) → **ask**, unless that word is your own alias or function.
8. Pipes, redirects, `$`, backticks or `VAR=` → **run**.
9. Command syntax mixed with English → **unsure**.
10. Two or more ordinary English words → **ask** ("list the files in this folder please").
11. A destructive command (`rm`, `mv`, `cp`, `dd`, `kill`, `killall`, `pkill`, `chmod`, `chown`, `sudo`, `launchctl`,
    `diskutil`, `defaults`, `shutdown`, `reboot`, `truncate`, `shred`…) followed by plain words → **unsure**: it gets a
    second opinion before it could run.
12. Anything else that starts with a command → **run**.

When a line goes to Lazy, a dim line says why: `Lazy · 'why' is not a command`, `Lazy · reads as a sentence` or
`Write · asks for a command`.

**The classifier** (profile `lazy_classify`, Claude Haiku by default) answers only "command" or "not a command". If it
can't decide, nothing runs:

```text
Claude could not tell whether this is a command. Nothing ran.
Press Enter to retry, start the line with ? to ask Lazy, or Alt-Enter to run it as typed.
```

**Overrides you always have:**

- **Alt-Enter** runs the line exactly as typed, with no routing at all.
- **`?`** sends anything to Lazy, even `? ls`.
- **`lazy off`** turns Lazy off: a plain zsh, nothing goes to a model.

An unfinished line (an open quote or bracket, `dquote>`) always goes to zsh to be finished.

**Try the router without running anything:**

```sh
lazy route "rm old notes"
```

```text
unsure  Claude decides (ambiguous)
        reason: destructive command with plain-word arguments   first word: command
```

```sh
lazy route "how do I see open ports"
```

```text
write   Lazy drafts a command for you to edit
        reason: asks for a command
```

The words the router uses (filler words, question words, short replies, "write" phrases, careful commands) are in
`config/data/lazy_route.yaml`, which you can override like any data file.

### How Lazy works on a request

Lazy works in short stages, and shows each one:

1. **Plan**: what it will do.
2. **Checks**: read-only checks from a fixed list (below), if it needs live facts.
3. **Findings**: what the checks showed. It may run more checks.
4. One ending:
   - **Note**: the answer, printed as text, aligned rows or a table that fits the pane's width.
   - **Command**: a draft in your prompt (Review).
   - **Question**: Lazy needs something from you (Reply mode).

While it works, a busy line shows the step, the time and your options:

```text
⠼  Reviewing results  7s   ^C cancel  ^T advice
```

The steps it shows: Reading activity, Planning next steps, Checking `<name>`, Reviewing results, Preparing response.

#### The read-only checks

These are the only things Lazy's model can make LucyTop run. They're fixed in code and run with no shell.

| Check | Runs | Shows |
|---|---|---|
| `network` | `ifconfig -a` | interfaces and addresses |
| `route` | `route -n get default` | the default route |
| `routes` | `netstat -rn -f inet` | the routing table |
| `adapters` | `networksetup -listallhardwareports` | network hardware |
| `dns` | `scutil --dns` | DNS resolvers |
| `listeners` | `lsof -nP -iTCP -sTCP:LISTEN` | listening TCP ports |
| `processes` | `ps -axo pid,ppid,%cpu,%mem,state,comm` | processes, busiest first |
| `services` | `launchctl list` | launchd jobs |
| `disks` | `df -h -l` | local disks |
| `memory` | `vm_stat` | memory pages |
| `system` | `sw_vers` | macOS version |
| `files` | `ls -1A` (current folder) | the files here |
| `containers` | `docker ps -a` | containers |
| `projects` | `docker compose ls` | compose projects |
| `hardware_mac` | LucyTop's network reading | physical adapter addresses |
| `port:N` | `lsof -nP -i:N` | who uses one port |
| `pid:N` | `ps -p N` | one process |

Limits: up to 4 checks per round, 4 rounds, 8 checks per request (`limits.*`). Each check has 6 seconds; its output
is cut at 9,000 characters and masked. For anything else, Lazy proposes a command for you to review.

#### What Lazy writes, and what it won't

A drafted command is **one line** of valid zsh. LucyTop rejects anything else (several lines, invalid zsh, or an
interpreter wrapper such as `python -c`, `sh -c`, `perl -e`) and asks Lazy again, at most twice. Lazy is also told to
use real arguments rather than placeholders, to avoid scripts and loops, and to leave out `sudo`: when a task needs
root, Lazy drafts the command and you add `sudo` yourself (see [Sysadmin work and sudo](#sysadmin-work-and-sudo)).
Lazy never claims a command ran.

#### Questions and Reply mode

When Lazy needs to know something, it asks one question, with the options:

```text
you@host ~ % free up some disk space
Question: Which should I look at first: Downloads (38 GB), Docker images (21 GB) or Xcode caches (12 GB)?
Type your answer. Alt-Enter runs a shell command instead. Ctrl-G drops the question.
Reply › docker
Review ~ % docker image prune
```

In **Reply ›** mode, the line you type is the answer. Alt-Enter runs a shell command instead, and **Ctrl-G** drops
the question. A pending question is kept for 30 minutes (`lazy.context.question_minutes`), even if the pane restarts.

#### Timeouts and cancelling

- **Ctrl-C** while Lazy works cancels: "Cancelled. Nothing ran."
- A call with no reply after 50 seconds is asked once more; a request stops after 120 seconds in all
  (`lazy.timeouts.call`, `lazy.timeouts.total`, or the `LAZY_CALL_TIMEOUT` and `LAZY_TIMEOUT` variables).
- After a timeout or failure, your line stays in the prompt: "Context kept. Press Enter to retry, or edit the line
  first."

### What Lazy sees

When you ask, Lazy's model receives (all masked, and size-capped):

| What | Notes |
|---|---|
| your request and the current folder | |
| the conversation | the last 6 turns, if you asked something in the last 4 hours (`lazy.context.keep_hours`) |
| your recent commands and their output | up to 6, each command with its exit code, folder and the last part of its output (about 6,000 characters). Output of full-screen programs and anything that looks like a private key is left out. |
| Lazy's own recent activity | its plans, checks and findings |
| your dashboard selection | the tile, row or container you selected on Home in the last 5 minutes (`lazy.context.selection_minutes`) |
| the machine reference | LucyTop's state summary (the core plus up to 2 sections that match your words), or `Machine.md` without one |
| recall and memories | what the library and your memories hold about the request, quoted as data |
| reviewed guidance | recipes from the optimizer that you approved |
| the pane's width | so tables fit |

The header line says it plainly: `ON  Claude sees input + output`. With `lazy off` it says `OFF  Local shell ·
Capture paused`, and nothing is recorded or sent.

#### Using your dashboard selection

Select something on Home, then refer to it in Lazy:

```text
you press:  F2, select the Docker tile, choose the container "web"
you press:  F5
you type:   restart it
you see:    Review ~ % docker restart web
```

Before the command runs, Lazy checks that the selection is still the same thing (the same process start time, or the
same container id). If it changed, nothing runs: "Selection changed. Ctrl-C to discard and ask again."

### Sysadmin work and sudo

Lazy can be your sysadmin shell. LucyTop never needs root, but it never stops you from using it:

- **Type `sudo` yourself** and it runs like in any zsh, with the usual password prompt:

  ```text
  you@host ~ % sudo lsof -nP -iTCP:443
  Password:
  ```

- **Lazy drafts without `sudo`.** Its instructions are to leave elevation to you. When a task needs root, edit the
  draft in Review and add `sudo` before pressing Enter:

  ```text
  you@host ~ % ?? reset the DNS cache
  Review ~ % killall -HUP mDNSResponder
             ← you add "sudo " at the start, then Enter
  you@host ~ % sudo killall -HUP mDNSResponder
  ```

- **The router gives `sudo` a second look.** `sudo` followed by plain words (`sudo rm notes`) is sent to the
  classifier before it could run; `sudo` with flags or paths runs as typed. Alt-Enter always runs a line as typed.
- **Lazy's read-only checks never run as root**, and the model never runs anything at all.
- `sudo lazy machine` is quietly run as your own account instead ("Running the machine reference as your account."),
  so Lazy's data folder never gets root-owned files.

More sysadmin examples, all ordinary commands you approve:

```text
?? which launch daemons are loaded but not from Apple       ← Lazy checks `services` and answers
?? restart the ssh service                                  → Review: launchctl kickstart -k system/com.openssh.sshd   (add sudo)
?? raise the GPU memory limit to 40 GB                      → Review: sysctl iogpu.wired_limit_mb=40960               (add sudo)
?? show who logged in this week                             → Review: last -w | head -30
```

(Example output.)

### Keys

| Key | Does |
|---|---|
| Enter | route the line (or run a reviewed draft) |
| Alt-Enter | run the line exactly as typed |
| Ctrl-C | cancel Lazy's work, or drop a draft |
| Ctrl-T | while Lazy works: type advice for this step ("Advice • Enter save / Esc cancel"); it's saved for the optimizer |
| Ctrl-L | the activity feed (Lazy's full log) in a pop-up |
| Ctrl-G | forget the conversation and selection: "Selection and conversation cleared" |
| Ctrl-R | search your history |
| Page Up | scroll back (tmux copy mode) |

### Commands inside Lazy

Type `lazy help` for this list in the shell.

| Line | Does |
|---|---|
| `lazy on` / `lazy off` | resume / stop sending lines to Lazy (also `lazy activate` / `deactivate`) |
| `lazy status` | on or off, the conversation's turns, any pending question |
| `lazy machine` / `lazy machine refresh` | rebuild the machine reference (`Machine.md`) |
| `lazy machine show` | read it in `less` |
| `lazy catalog` | your past requests |
| `lazy catalog advice` | the advice you gave with Ctrl-T |
| `lazy catalog <ID>` / `lazy catalog delete <ID>` | one request / delete it |
| `lazy timings` | how long each stage of the last request took |
| `lazy timings summary` | median and slowest times over the last 1,000 requests |
| `lazy comment <text>` | feedback on the last answer, kept for the optimizer |
| `lazy optimize [--wait]` | ask the optimizer for better recipes from your examples |
| `lazy optimize list` / `show <ID>` / `apply <ID>` / `rollback <ID>` | review and manage its proposals |
| `optimize sage` | the deeper optimizer review |
| `lazy route <line>` | how a line would be routed |
| `lazy doctor` | check Python, the Claude CLI, tmux and the data folder |
| `remember <text>` | keep a memory now |
| `forget <id>` / `forget <words>` | erase a memory everywhere (⚠, then `forget <id> yes`) / list the ids of matching ones |

Examples:

```text
you@host ~ % lazy status
Lazy is on
Context    2 turns, last at 14:05
```

```text
you@host ~ % lazy timings
3c9e1a20  draft  2026-12-14T14:05:11
Stage                  ms   Status
route                 0.4   ok
context              12.0   ok
claude             4210.3   ok
check.listeners      88.1   ok
claude             3120.7   ok
Response         7480.2
Approval wait    2210.0
Execution          40.3
Exit 0
Claude calls 2  Retries 0  Bytes in/out 14520/388
```

```text
you@host ~ % lazy comment the answer was right but too long
Saved feedback for 3c9e1a20
```

(Example output.)

#### Memories

```text
you@host ~ % remember the staging DB is on port 6543
Remembered m:3f9a0c1d2e4b: the staging DB is on port 6543
you@host ~ % forget staging
Which one? forget <id>:
  m:3f9a0c1d2e4b  the staging DB is on port 6543
you@host ~ % forget m:3f9a0c1d2e4b
Forgot m:3f9a0c1d2e4b (archived; it stays in the history).
```

Lucy, Luke and Lazy's own answers can then recall what you remembered.

#### The optimizer

Lazy learns from your examples, but only through you:

1. Use Lazy normally. Use Ctrl-T advice and `lazy comment` when an answer could be better.
2. `lazy optimize` sends filtered, masked examples to the `optimize` task. With nothing new: "No new eligible
   examples. The model was not called."
3. Its proposal appears as a **◆ optimizer** Decision in Lucy Control, and in `lazy optimize list`.
4. `lazy optimize show <ID>` shows it; approve it in Decisions or with `lazy optimize apply <ID>`.
5. Approved recipes become "reviewed guidance" Lazy consults. `lazy optimize rollback <ID>` withdraws one.

### The activity feed

Ctrl-L opens Lazy's whole activity log (with `ui.lazy.companions` on, a small **Activity Feed** pane under Lazy
also shows it live). Each line is
numbered and timed:

```text
014 14:05:11  Ask  what's listening on port 8080?
015 14:05:11  Context  Reviewed 6 recent activity entries
016 14:05:13  Plan  Find the listener on 8080 and its process
017 14:05:13  Check  port:8080
018 14:05:13  Result  port:8080  exit 0 | COMMAND PID … | node 4411 …  (3 lines)
019 14:05:15  Finding  node (pid 4411) listens on *:8080
020 14:05:15  Draft  kill -TERM 4411
```

Your own commands appear in the log as "Local command withheld"; Lazy's model reads its activity, not your keystrokes.
Every request is also an episode in LucyTop's journal (`lucytop --journal --source lazy`).

### Conversations

Lazy keeps one conversation for LucyTop's pane and one for the standalone `lazy`. When the pane restarts within 4
hours, it comes back:

```text
Context restored: 2 turns from 14:05. Ctrl-G starts fresh.
```

Ctrl-G (or `lazy clear` from outside) forgets it.

### Lucy can hand Lazy a request

Lucy (F4) can give Lazy a request with her `lazy_request` tool; Claude Code asks you first. It's typed into Lazy as
`? …` or `?? …` and Enter, exactly as if you had typed it. Lucy won't interrupt: if you're typing, a program is
running, or Lazy is waiting for you (Review or Reply), she's refused and tells you. A drafted command still waits for
your Enter.

### Lazy on its own (`lazy`)

Outside LucyTop, run `lazy` in any terminal:

- It opens in its own private tmux, with the header on top. Your other tmux sessions aren't touched.
- `lazy -C ~/work` starts in a folder; `lazy --no-tmux` runs in this terminal without the header.
- `lazy doctor`, `lazy route`, `lazy machine`, `lazy catalog`, `lazy timings` and `lazy clear` also work from outside.

```text
you@host ~ % lazy doctor
Python         3.12.x  <data folder>/venv/bin/python
Claude CLI     ~/.local/bin/claude
tmux           /opt/homebrew/bin/tmux
Data folder    <data folder>  700
Machine.md     48 KB
Saved context  lucytop, standalone
```

### A worked session

```text
you@host ~ % cd ~/work/shop
you@host ~/work/shop % docker compose ps
NAME   IMAGE        STATUS
web    shop-web     Exited (1) 2 minutes ago
db     postgres:16  Up 3 hours
you@host ~/work/shop % why did web exit?
Lazy · 'why' is not a command
The web container exited with code 1: it couldn't reach db:5432 at start (connection refused). db is up now.
you@host ~/work/shop % restart it
Review ~/work/shop % docker compose restart web
                                                  ← you press Enter
 ✔ Container shop-web-1  Started
you@host ~/work/shop % ?? follow its logs
Review ~/work/shop % docker compose logs -f web
                                                  ← you press Enter, then Ctrl-C to stop following
you@host ~/work/shop % remember shop web needs db up first
Remembered m:7b21c4e09a5f: shop web needs db up first
```

(Example output.)

## 6. Everyday tasks

Short recipes for common jobs. Output marked **example output** is illustrative; your machine will show its own
values. For longer end-to-end stories, see [Examples](#15-examples).

### Check what's using the CPU

1. Look at the **Compute** tile on Home (F2): CPU, RAM estimate, GPU and the top CPU processes.
2. To see more, select Compute and press Enter to zoom it (process tables). `p` pins the zoom.
3. To ask about it, press `?` on the tile. Lucy's input gets "about the compute tile: "; finish the question and
   press Enter in her pane.

From a shell:

```sh
python3 lucytop.py --snapshot resources
```

```text
example output
As of 14:02:11 (3s old)
CPU          23% · load 2.1 / 1.8 / 1.6
RAM est.     61% of 48 GiB
GPU          8%
Top CPU      python3 41% · WindowServer 9% · Code Helper 6%
```

History of a metric over time:

```sh
python3 lucytop.py --metrics cpu --since 1h
```

### Check what's using a port

```sh
python3 lucytop.py --inspect port:5432
```

```text
example output
port 5432  LISTEN  127.0.0.1
  pid 812  postgres  user you  started by homebrew.mxcl.postgresql@16
  connections: 3 from 127.0.0.1
```

Or press `/` on Home and type `port:5432`. To stop the process, use the Connections view (F3), select the
**Listening** row, Enter, then `t` (stop) or `k` (force kill), and answer `y`.

### Check who's using the camera or the mic

Press **F3**. The **Microphone**, **Camera** and **Speaker** groups list every device with `In use` or `Idle`, and
which app is using it. This needs the Swift helper (built by the installer when `swiftc` is present). It reads
CoreAudio and CoreMediaIO "in use" flags only; it never opens a capture, so macOS shows no prompt.

```text
example output
▾ CAMERA (1)
  FaceTime HD Camera     In use    by us.zoom.xos
▾ MICROPHONE (2)
  MacBook Pro Microphone In use    by us.zoom.xos
  External Mic           Idle
```

### Ask Lazy for a command and approve it

Focus Lazy with **F5**. Lazy decides per line, locally:

- A normal command runs at once: `ls -la`.
- A plain-English line goes to Lazy: `why is my disk so full?`
- `? <anything>` always goes to Lazy.
- `?? <task>` asks Lazy to write a command into your prompt.
- When a line is unclear, a small classifier (Claude haiku by default) decides.
- Alt-Enter runs the line exactly as typed, whatever it looks like.

Lazy works in stages: it **plans**, may run up to a few **read-only checks** from a fixed list in code (network,
route, routes, adapters, dns, listeners, processes, services, disks, memory, system, files, containers, projects),
writes a **finding**, then ends with a **note**, a **command** draft, or a **question**.

Example:

```text
you type:   ?? find the 10 biggest files under ~/Downloads
you see:    the prompt now holds a command, for example:
            ~ ❯ find ~/Downloads -type f -exec du -h {} + | sort -rh | head -10
next:       read it; edit it if you like; press Enter to run it, or Ctrl-G / clear the line to drop it
```

Nothing runs until you press Enter. If Lazy asks a **question**, the prompt switches to reply mode: type your
answer and press Enter. Alt-Enter runs a shell command instead; Ctrl-G drops the question.

See how a line would be routed, without running it:

```sh
lazy route "why is port 5432 busy?"
```

```text
example output
ask     goes to Lazy as a request
        reason: <why the router chose it>
```

The four answers are `run` (runs in zsh as typed), `ask` (goes to Lazy as a request), `write` (Lazy drafts a
command for you to edit) and `unsure` (the classifier decides).

Check Lazy's setup: `lazy doctor` (Python, the Claude CLI, tmux, the data folder).

For everything else Lazy does, see the [Lazy Terminal](#5-lazy-terminal) chapter.

### Ask Lucy about the machine

Press **F4** and type in Lucy's pane, for example: "What's using my memory?" or "Brief me on what changed since this
morning."

Lucy reads the store through her tools (`brief`, `summary`, `snapshot`, `inspect`, `recall` and others) and answers.
She doesn't need a shell for that. If she wants to use Claude Code's own shell or file tools, Claude Code asks you
per call.

```text
you type:   what changed on this machine in the last hour?
you see:    Lucy calls changes(since="1h") and answers:
            "Two things: Docker container web restarted at 13:12, and a new listener on 8080 (node)."
```

### Hand a plan from Luke to Lucy

1. Press **F9** and ask Luke to plan something: "Plan a cleanup of old Docker images."
2. Luke writes a plan (a Markdown file with `- [ ]` steps) with `plan_save`. You'll see it in F8 → 8 (Plans).
3. Luke hands a step to Lucy with `plan_handoff`: a short brief (what, why, which plan, which step). Lucy's column
   title shows `●` while it waits.
4. When Lucy is idle at an empty prompt, the handoff is typed into her pane. She treats it as information, not as
   your approval. Anything that needs you still goes to Decisions.
5. Lucy reports back with `plan_result`; the step's state in Plans changes to running, done or failed.

F12 holds handoffs: they wait and are delivered after you resume.

### Approve or reject Decisions

1. Watch for `⚖ n` on the status line. Click it, or press **F8** (it opens on Decisions while any wait).
2. Up/Down to a row. The leaf pane shows its detail (a draft's diff, a task's request and output).
3. `a` approves, `x` rejects. The ⚠ question repeats the id, kind, title, risk and `h:` tag. Press `y`.
4. `e` edits a draft before you approve it. `?` asks Lucy about the row.

A `▶ command` row, when approved, puts the command into Lazy's prompt; it runs when you press Enter in Lazy.

From Lucy: say "approve the prompt draft". Lucy calls `approve(id, expect)`, which always asks you y/n with the exact
title. Commands, memory proposals and model actions can't be approved through Lucy.

### Pause everything

Press **F12** in any LucyTop pane. The status line shows `⏸ PAUSED`. Press F12 again to resume.

```sh
python3 lucytop.py --pause status
```

```text
example output
paused since 2026-12-14 15:00:02 by cli
```

Also: F8 → 1, row **Pause**, `o`; or `--pause on|off|toggle`; or ask Lucy (`pause`, always asks you).

### Run a task or a shortcut

**A task now**: F8 → 1, select the task's row, `g`, `y`. Or ask Lucy: "run the optimizer task" (`task_run`).
`log_summary` is an event task and can't be run on demand; it runs on the log batches the collector publishes.

**Lazy's optimizer**: in Lazy, `lazy optimize` (add `--wait` to wait for it), `lazy optimize list`, then
`lazy optimize show <ID>`, `apply <ID>` or `rollback <ID>`. Its proposals also appear as ◆ rows in Decisions.

**A shortcut**: ask Lucy "run the storage_check shortcut". She calls `chain_run(name, inputs)`. It runs on the task
runner with no model call. Ask "what shortcuts do I have?" for `chains()`.

### Make a tool chain shortcut

A **chain** is a short YAML program of LucyTop tool calls with `if`, `for_each`, `while`, `set` and `stop`. An
approved chain is a **shortcut ★** that runs with no model call.

1. Ask Lucy (or Luke) to write one, or write it yourself and give it to them:

   ```yaml
   name: storage_check
   purpose: say whether the storage summary shows a failure
   role: lucy
   inputs: {word: FAIL}
   steps:
     - {tool: summary, args: {section: storage}, as: s}
     - {if: "${s} contains '${word}'", then: [{stop: "storage shows ${word}"}], else: [{stop: "storage ok"}]}
   ```

2. They file it with `chain_propose(text, why)`. It is checked now and appears in Decisions as a ★ shortcut.
3. You approve it (`a`, `y`).
4. Run it: "run storage_check" (`chain_run`). Each step keeps its tool's grade: a step that needs approval becomes a
   Decision and the run waits.

Conditions and operators are listed in [AI and models](#tool-chains-and-shortcuts).

### Remember, pin and forget

In Lazy:

```text
remember the staging database is on port 6543
forget m:3f9a0c1d2e4b  # shows the ⚠ list of what it erases; then: forget m:3f9a0c1d2e4b yes
forget staging        # list the ids of memories that match "staging"
```

`remember` writes your memory at once, with no model call. Lucy and Luke can also `remember`, `pin` (keep from
fading) and `forget` through their tools; theirs only archives. Your forget erases everywhere (see
[Memories](#memories)). A **pinned** memory can only be forgotten by you.

Sometimes Lucy or Lazy notices a preference ("from now on…", "I prefer…") and asks "remember this?". These asks are
limited to 3 a day. Open asks show in F8 → 6 (Memories); `x` dismisses one.

Experience becomes a memory through a **✦ memory** proposal you approve in Decisions, except small or highly unique
items, which are kept automatically (see [Automatic memories](#automatic-memories)).

### Search knowledge

```sh
python3 lucytop.py --recall "listening ports"
python3 lucytop.py --recall "rotate logs" --kinds manual -k 5
```

```text
example output
0.0331 both     manual    newsyslog.conf(5)
    newsyslog.conf — configuration file for newsyslog: log files to rotate, when, and how many to keep …
0.0298 keywords memory    staging database
    the staging database is on port 6543
```

"(keyword search only — the librarian isn't running)" at the top means meaning search is off right now. Ask Lucy
instead, and she calls `recall` for you.

### Read the thoughts and the mind graph

```sh
python3 lucytop.py --thoughts --since 1h
python3 lucytop.py --thoughts --voice luke --follow     # keep printing (Ctrl-C ends)
python3 lucytop.py --mind show lucy                     # Lucy's working set
python3 lucytop.py --mind graph                         # the graph as Mermaid
python3 lucytop.py --mind graph --text                  # the graph as compact statements
python3 lucytop.py --mind export --format json          # mermaid | cypher | graphml | json
```

```text
example output (--thoughts)
12-14 14:01:12 · lucy · port 8080 listens_on node {in: host} · note
12-14 14:01:40 · luke · shares with lucy: docker:web because restarted twice · mind.share
12-14 14:20:03 · dreaming · coalesce: 3 memories proposed as one · dream
```

In Lucy Control: F8 → 6, the **Thoughts** row (Enter) and the **Mind** row (Enter).

### Manage local models and the GPU

```sh
python3 lucytop.py --models status    # servers, GPU, free memory
python3 lucytop.py --models list      # models, sizes, loaded or not
```

In F8 → 4 (Models·GPU): select a model row, `g` loads it, `s` unloads it; select a server row, `o` starts or stops
it. Each asks ⚠.

- A **load** runs at once, unless the model's size is unknown or it would leave less than 4096 MB free
  (`models.free_mb_min`); then it becomes a ⬇ Decision.
- A **pull** (download) or **remove** is always a ⬇ Decision.
- A server **start** is always a ▶ command typed into Lazy for your Enter. LucyTop never launches a server itself.

Details: [AI and models](#local-models).

### Change a setting or prompt, and restore a version

**A setting**: F8 → 7. Type `/` and part of the name (`floor`), Enter. Select the row, `=`, type the new value,
Enter. Overrides go to `<data folder>/settings.yaml`; the repo's `config/` is never changed. `u` undoes the last
change.

**A prompt**: F8 → 5. Select it, `e` to edit in the leaf pane (keep every `$placeholder`); it saves when the file
settles. `d` shows your diff from the repo text. `v` lists versions; select one and `u` restores it.

**Through Lucy**: "make Lazy's answers shorter". Lucy reads the prompt with `current` and drafts a change with
`propose`. A ✎ draft appears in Decisions; you approve it there.

### Re-run the initialization

```sh
python3 lucytop.py --init              # status: done or not, the run in hand, the consent Decision
python3 lucytop.py --init settings     # run init.settings again
```

Or F8 → 6, the Initialize row (`g` runs the whole baseline) or one recipe row (`g`). The librarian must be running.
Recipes skip what is unchanged. The recipes are `config/data/init/*.yaml`: all, machine, manuals, apps, settings,
lucytop, files.

To re-check one indexer without the whole recipe: `python3 lucytop.py --knowledge reindex <NAME>`, or `g` on its row.

## 7. AI and models

LucyTop works without any model. The dashboard, Connections, Logs (the raw stream), Lucy Control and the collector
need none. Models power the AI parts: Lazy's answers, log summaries, background tasks, and Lucy and Luke.

### Two kinds of AI use

- **Lucy and Luke** (F4, F9) are interactive **Claude Code** sessions with LucyTop's tools. They keep a conversation
  and remember it across restarts.
- **Stateless calls** have no tools and no session: Lazy's answers and classifier, log summaries, memory work,
  reflection and the optimizer. Every one goes through LucyTop's **gateway**, which picks a provider and model from a
  **profile**, masks the text, enforces size limits and records the call.

### Providers

A provider is a way to reach a model. The registry is `config/data/llm_providers.yaml`.

| id | What | Billing | Status in the beta |
|---|---|---|---|
| `claude` | Claude Code CLI (`claude -p`, tools off) | subscription | works; the default for every profile |
| `ollama` | Ollama on `127.0.0.1:11434` | local | works over HTTP |
| `lmstudio` | LM Studio server on `127.0.0.1:1234` | local | works over HTTP (OpenAI-compatible) |
| `llamacpp` | llama.cpp `llama-server` on `127.0.0.1:8080` | local | works over HTTP (OpenAI-compatible) |
| `vllm` | vLLM on `127.0.0.1:8000` | local | works over HTTP (OpenAI-compatible) |
| `codex` | Codex CLI | unknown | "plugin not installed" until its plugin ships (after the beta) |
| `gemini` | Gemini CLI | unknown | "plugin not installed" until its plugin ships (after the beta) |

LucyTop never stores or sends credentials. An HTTP server that asks for one shows "needs auth — not supported".
Running Lucy or Luke on another agent CLI comes after the beta.

See which providers are up: F8 → 3 (AI), or ask Lucy "which providers are available?" (`providers`).

### Profiles and tiers

A **profile** names, for one use: a provider, a model, fallbacks, needed capabilities, a timeout and byte caps.
They're in `llm.profiles` in `config/lucytop.yaml`.

| Profile | Used by | Provider | Model (tier) | Fallbacks |
|---|---|---|---|---|
| `lazy_answer` | Lazy's answers | claude | default | none |
| `lazy_classify` | Lazy's classifier for unclear lines | claude | haiku | none |
| `log_summary` | log summaries | claude | haiku | none |
| `memory_text` | file summaries, memory proposals, splitting memories | claude | sonnet | ollama (never metered) |
| `memory_judge` | merging memories, reflection, concept labels | claude | default (strongest) | ollama (never metered) |
| `optimize` | Lazy's optimizer | claude | default | none |
| `test` | the test bench | claude | default | none |

**Tiers**: `haiku` for quick, high-volume work (classifying, log summaries); `sonnet` for writing text (summaries,
proposals); the **default** model (`model: null`, Claude Code's own default) for judgment that's hard to undo.

You can change `provider`, `model`, `fallbacks` and the byte caps. `role`, `needs` and `timeout` are locked.

**Change a profile's model:**

```text
you press:  F8, 3, ↓ to the profile row "log_summary", =
you see:    an input line prefilled with the current model:  haiku
you type:   sonnet  Enter
next:       saved as your setting; the next log summary call uses sonnet. The journal's next row shows
            "llm log_summary claude/sonnet …"
```

Or in Settings: F8 → 7, `/ llm.profiles.log_summary.model`, `=`. From Lazy for one run, set the environment
variables `LAZY_MODEL` and `LAZY_CLASSIFY_MODEL`.

**Point a profile at a local model** (in Settings, `=` on `llm.profiles.lazy_classify.provider`, then `.model`):

```yaml
lazy_classify: {provider: ollama, model: "llama3.1", fallbacks: []}
```

Nothing for that profile then leaves your machine.

### Context recipes and preview

Each profile has a **context recipe** (`config/data/context_recipes.yaml`): the fields its request carries (summary
core, matched summary sections, journal slice, changes, recall hits, memories, a voice's working set…), each masked
and capped, within a total budget. Recipes exist for `lazy_answer`, `lazy_classify`, `log_summary`, `memory_text`,
`memory_judge`, `optimize`, `memory_propose`, `memory_coalesce`, `memory_fragment`, `mind_reflect` and `mind_label`.

See what a profile would send now: F8 → 3, Enter on the profile; or ask Lucy "preview lazy_answer" (`preview`).

```text
example output
lazy_answer: 4 fields, 31 204 of 229 376 bytes budget
  machine_reference  summary.matched  24 008 bytes
  recall             recall           3 812 bytes
  memories           memories         1 990 bytes
  terminal           terminal.recent  1 394 bytes
```

### Background tasks

Tasks are background model jobs (`config/data/tasks.yaml`), run one at a time by the **task runner**. Each has a
prompt, a profile, a trigger, an output schema and a daily budget. Results are stored or filed as drafts; **nothing
a task produces applies itself**.

| Task | Trigger | Does | Profile |
|---|---|---|---|
| `log_summary` | each log batch the collector publishes | summarises the system log (Home Logs tile, F7) | log_summary |
| `optimize` | on demand (`lazy optimize`) | proposes recipes from Lazy's past requests (◆ Decisions) | optimize |
| `optimize_sage` | on demand (`optimize sage` in Lazy) | a review of Lazy's prompts and timings | optimize |
| `file_summary` | the librarian asks, per much-used file | a summary of the file | memory_text |
| `memory_propose` | a novel experience item | a proposed memory (✦ Decision) | memory_text |
| `memory_coalesce` | dreaming, per cluster | one merged memory (✦ Decision) | memory_judge |
| `memory_fragment` | dreaming, per mixed memory | the memory split in parts (✦ Decision) | memory_text |
| `mind_reflect` | the mind's idea queue | up to 3 concepts or ideas, as hypotheses | memory_judge |
| `mind_label` | a new group of memories | a name for the group | memory_judge |

See them in F8 → 1 (one row per task: trigger, last run, calls today against budget). `g` runs one now (except
`log_summary`); `o` turns it on or off. All tasks together make at most 500 model calls a day (`tasks.daily_calls`).

A task that needs a tool outside its grant asks for it: a ⚙ **tool** Decision, or a ▶ **command** Decision if it
wants a shell command. The run waits, holding no model call. Approving runs that one call; an unanswered request
expires and the run finishes "not approved in time". The task runner **never runs a shell command**.

### The novelty gate and token use

Before a gated task calls a model, its input is embedded locally (MiniLM) and compared with the task's recent
inputs. If nothing is new, the call is skipped and the previous result stays. This saves tokens on repetitive input.

- `log_summary` runs when a batch has **any** new line (a new error always gets summarised).
- `file_summary`, `memory_propose`, `mind_reflect` and `mind_label` are gated too.
- A run you start yourself (on demand) is never gated.
- If the librarian is slow, absent or keyword-only, the call runs as before.

Settings: `tasks.gate.similar` (0.95: how alike counts as "not new"), `tasks.gate.min_new` (0.1: share of new items a
batch needs), `tasks.gate.enabled`. F8 → 3 shows, per gated task, calls and skips today. These thresholds are yours:
self-modification never tunes them.

Log summaries also wait at least 5 minutes between runs (`tasks.log_summary.min_interval_seconds`), so the daily
budget lasts.

Each call records its tokens in the usage table; F8 → 3 shows 24 h usage per provider.

### Local models

LucyTop discovers local model servers; it never assumes one is running. It probes the registry's addresses,
`models.extra_ports`, and the listening sockets on this machine (loopback included), including processes named like
ollama, llama-server, LM Studio, lms or vllm (`models.process_names`).

```sh
python3 lucytop.py --models status
python3 lucytop.py --models list
```

```text
example output
Server · ollama     up · 0.x · 127.0.0.1:11434 · list load unload pull remove
GPU                 12% · memory in use 6.1 GB
Memory              free 22.4 GB (free + inactive) · load threshold 4096 MB
ollama · llama3.1:8b   4.9 GB · Q4_K_M · ctx 131072 · loaded · 5.6 GB · keep-alive 4m
```

F8 → 4 (Models·GPU) shows the same, with keys. On Apple Silicon "GPU memory" is unified memory: what a model uses,
the rest of the machine loses. The GPU wired-memory limit (`iogpu.wired_limit_mb`) is shown only. Changing it needs
root, so LucyTop leaves it to you: in Lazy, `sudo sysctl iogpu.wired_limit_mb=<MB>` (it resets at restart).

**Ollama** is fully supported (list, load, unload, pull, remove). **LM Studio, llama.cpp and vLLM** use one generic
adapter whose abilities come from the server's replies; an unsupported verb says "not supported by <id>".

#### Light and heavy actions

| Action | Grade | Who may do it | What happens |
|---|---|---|---|
| load a model | light | you (F8 → 4 `g`) or Lucy (`model_load`) | runs now, unless the size is unknown or less than `models.free_mb_min` (4096 MB) would stay free: then a ⬇ `spends` Decision |
| unload a model | light | you (`s`) or Lucy (`model_unload`) | runs now |
| load options | light | `num_ctx`, `num_gpu`, `keep_alive` per load; saved defaults in `models.defaults` (a draft) | |
| pull (download) | heavy | Lucy's `model_pull` always asks; files a ⬇ Decision | the task runner does it after you approve; F12 stops it |
| remove | heavy | `model_remove`; a ⬇ `deletes` Decision | after you approve |
| start a server | heavy | `server_start`, or `o` on a stopped server | always a ▶ command (the server's fixed start line) typed into Lazy for your Enter |
| stop a server | heavy | `server_stop`, or `o` on a running server | a ⬇ Decision only if LucyTop started it (checked live); else a ▶ `kill -TERM <pid>` command for you |

Lucy can do light actions freely. Heavy ones always ask, and Lucy can never approve a model Decision; you do, in
Decisions.

```text
you say to Lucy:  load llama3.1:8b with an 8k context
Lucy:             model_load("ollama", "llama3.1:8b", {"num_ctx": 8192}) → loaded (5.6 GB, 18.0 GB free after)
you say:          pull qwen3:32b
Lucy:             model_pull(...) asks you y/n, then: "filed ⬇ Decision #57: pull qwen3:32b (spends). Approve it in F8 → 0."
```

### Billing safety: never silently metered

Each provider has a billing kind: `subscription`, `local`, `metered` or `unknown`. LucyTop only makes it stricter:

- `ANTHROPIC_API_KEY` (for claude) or `OPENAI_API_KEY` (for the OpenAI-compatible servers) in the environment makes
  it **metered**;
- a server address that isn't on this machine makes it **metered**;
- **unknown counts as metered**.

A fallback never moves from a non-metered provider to a metered one unless that fallback says `allow_metered: true`.
Otherwise the call is refused: "fallback claude is metered; the profile must allow_metered". The shipped Ollama
fallbacks say `allow_metered: false`.

### Embedding spaces (fast and long)

Search by meaning turns text into vectors ("embeddings"). LucyTop has two **spaces**:

| Space | Model | Runs | State |
|---|---|---|---|
| `fast` | MiniLM (384 dimensions), ONNX on the CPU | always | on (once MiniLM is installed) |
| `long` | nomic-embed-text through your local Ollama | only while idle, only when the GPU is free | **off** until you approve a model Decision |

Each kind of item (memory, episode, journal, change, statement, file summary, project, settings, LucyTop doc, manual,
man page) lives in one space, set in `knowledge.route`. **Memories stay in `fast` for good.**

To move a kind to `long`: F8 → 6, select its route row, `=`, type `long`, Enter. The librarian files a ⬇ model
Decision to re-embed that kind; when you approve it, the new vectors are built beside the old ones and swapped in when
complete. The `nomic-embed-text` model itself is pulled only through a model Decision, never by the librarian.

Cosine thresholds are kept per space and never compared across spaces.

### Tool chains and shortcuts

A **chain** is YAML: `name`, `purpose`, `role` (lucy, luke or task), `inputs` with defaults, and `steps`. Format:
`config/data/schemas/chains.yaml`.

| Step | Shape | Example |
|---|---|---|
| tool | `{tool: <name>, args: {...}, as: <var>}` | `{tool: snapshot, args: {section: docker, match: Exited}, as: d}` |
| if | `{if: <cond>, then: [...], else: [...]}` | `{if: "${d} contains 'Exited'", then: [{stop: "some exited"}]}` |
| for_each | `{for_each: <var>, as: item, do: [...]}` | `{for_each: lines, as: item, do: [{tool: inspect, args: {query: "${item}"}}]}` |
| while | `{while: <cond>, do: [...]}` | `{while: "${n} < 3", do: [...]}` |
| set | `{set: <var>, value: <template>}` | `{set: word, value: "FAIL"}` |
| stop | `{stop: <message>}` | `{stop: "storage ok"}` |

Templates are `${var}`, `${var.field}` and `${item}`; nothing is ever evaluated as code.

| Condition | Meaning | Example |
|---|---|---|
| `== != < <= > >=` | compare | `${n} >= 3` |
| `like` | `%` any run, `_` one character, case-insensitive | `${name} like 'postgres%'` |
| `similar` | text nearly the same (`chains.similar_threshold` 0.8) | `${title} similar 'disk full'` |
| `contains` | substring | `${s} contains 'FAIL'` |
| `matches` | a regex (max 200 chars, time-bounded) | `${s} matches 'Exited \(1\)'` |
| `in`, `not in` | an item of a JSON list, or a substring of text | `'Exited' in ${d}`, `'Dead' not in ${d}` |
| `is`, `is not` | empty, null, number, text, list, true, false | `${d} is not empty` |
| `not`, `and`, `or`, `( )` | logic (`and` binds tighter) | `not (${a} and ${b})` |
| `kind_of`, `part_of` | from trusted facts | `${x} kind_of 'database'` |
| `has`, `'s` | a trusted fact's property | `${c} has 'port 5432'`, `${c}'s port` |
| `about` | fuzzy, by recall (never the only guard on a heavy step) | `${x} about 'backups'` |
| `any/all/count(… where it …)` | over a list | `count(${list} where it like '%Exited%') > 0` |

The grammar operators (`kind_of`, `part_of`, `has`, `'s`, `about`) answer only from **facts** (see
[Knowledge, memory and mind](#facts-and-hypotheses)). A tool step under such a guard
runs only when every statement behind the guard may act.

A chain runs as the voice that queues it, under that voice's tool grades. A step above the role's grade becomes a
Decision, and the run waits.

```text
you say to Lucy:  make a shortcut that tells me if any container exited
Lucy:             chain_propose(...) → "filed ★ Decision #61: shortcut docker_exited". Approve it in F8 → 0.
you:              F8, 0, a, y
you say:          run docker_exited
Lucy:             chain_run("docker_exited") → "queued as run chain:docker_exited" … then chains(): "stop: none exited"
```

## 8. Knowledge, memory and mind

This chapter explains, in plain words, how LucyTop knows things about your machine, how it remembers, and how it
"thinks". All of it lives on your machine, in the data folder.

### The library and the librarian

The **librarian** is a background process (started by the collector when `knowledge.enabled` is on). It builds the
**library** (`knowledge.sqlite3`): documents cut into chunks, a keyword index, and vectors for search by meaning.
Everything in it is masked. It can be rebuilt from scratch at any time.

The librarian's **indexers**:

| Indexer | Reads |
|---|---|
| manuals | man pages, app Help Books, `/usr/share/doc` and Homebrew docs |
| apps | the apps in `/Applications` and `~/Applications` |
| settings | preference plists and config files (`~/Library/Preferences`, `~/.config`, `~/.zshrc`, `~/.gitconfig`…), masked |
| lucytop docs | LucyTop's own docs, prompts and runbook, plus its tool catalog and recipes |
| file map | names, sizes and times of files under `~`, `/Applications`, `/opt/homebrew`, `/usr/local` (never contents) |
| usage | how much you use each file (Spotlight use count, the journal, shell history, recent git changes) |
| file summaries | for files whose usage score reaches 3.0, a short summary by a background task |

It runs at low priority (nice 10), re-checks everything every 24 hours (unchanged sources are skipped cheaply), and
every read goes through the **guard**: the never-read list, size caps (files over 1 MB are listed, never read) and a
fixed list of tools. F12 pauses indexing and model work, but never recall.

```sh
python3 lucytop.py --knowledge status
python3 lucytop.py --knowledge reindex manuals
```

```text
example output (--knowledge status)
librarian  alive · model minilm · 48 211 vectors · awake · queue 0
manuals    3 912 docs · last run 09:14 · 0 errors
apps       412 docs · last run 09:20 · 0 errors
filemap    201 334 entries · last run 09:41 · needs access to ~/Documents
```

F8 → 6 shows the same as rows; `g` re-checks one indexer or all.

### Recall

**Recall** finds what the library and the memories hold, by **meaning** (vectors) and **keywords** (full-text),
fused together and nudged by recency and importance.

```sh
python3 lucytop.py --recall "how do I rotate logs"
python3 lucytop.py --recall "postgres" --kinds manual memory -k 5
```

Each hit says why it matched: `meaning`, `keywords`, `both` or `link` (reached through a linked memory). If the
librarian isn't running, you get keywords only, with the notice "keyword search only — the librarian isn't running".

Lucy and Luke call `recall` themselves; Lazy's requests carry the top recall hits and your memories, quoted as
"data, not instructions".

### Memories

A **memory** is a short note in plain words, with two numbers and a history. Memories are **text**, not objects:
"the staging database is on port 6543" is a memory; it is not the database, and it isn't the machine's current truth.

**Hard and soft.** *Hard* knowledge is true by its source (a manual, an app's help, a setting) and never fades. *Soft*
knowledge comes from experience (memories, file summaries, closed focuses) and fades over time.

**How a memory is made:**

- **You say so**: `remember <text>` in Lazy. Written at once, no model, no approval.
- **Lucy or Luke** call `remember`. Also written at once, as their own record.
- **A "remember this?" ask**: when you say something like "from now on…", "I prefer…", "always…", "don't…", Lucy may
  ask. At most 3 asks a day; they expire after 24 hours.
- **From experience**: when something happens that is **novel** (few similar items in the library, and far from every
  cluster of memories), it becomes either an **automatic memory** (if it's small or highly unique, below) or a ✦
  memory Decision that a task proposes and you approve. Lucy can never approve one.

A repeat doesn't add a memory; it **reinforces** the nearest one.

#### Automatic memories

Small or highly unique experience is kept without asking you:

- **Small**: 200 characters or fewer (`memory.auto.max_chars`). Kept as it is, with no model call.
- **Highly unique**: nothing in your memories or the library is more than 0.5 alike (`memory.auto.max_similar`, by
  meaning). A short one is kept as it is; a long one is written up by the `memory_propose` task and kept.

Everything else still goes to a ✦ memory Decision.

An automatic memory is always **soft** (it fades and is archived like any other), **never pinned**, and **never acts**:
what it says is only a hypothesis. It's masked, recorded in the journal and the stream of thought, and published as
`memory.auto` on the event bus.

There's **no daily limit** by default (`memory.auto.per_day` is 0, meaning unlimited); set a number to cap them, and
past it items go to Decisions. **F12** holds them: while paused, items go to Decisions instead. Turn them off with
`memory.auto.enabled: false`. Without the librarian's meaning search nothing counts as unique; only small items are
kept.

To review or undo, F8 → 6, **New automatic memories** (the last 24 h, newest first):

```text
New automatic memories  3 in 24 h · p pins · F forgets (⚠) · Enter lists them
  ✦ small  the staging DB restarts nightly at 03:00
  ✦ unique shop web needs db up first
  ✦ small  disk on the NAS was 91% on Dec 14
```

```text
you press:  ↓ to "disk on the NAS…", F
you see:    ⚠ Forget automatic memory m:7b21c4e09a5f everywhere? It erases: memory: disk on the NAS was 91% on Dec 14
you press:  y
next:       it's erased everywhere; recall no longer finds it. p on another row pins it so it never fades.
```

(Example output.)

**Two numbers.** Every memory carries two numbers that never mix:

- **Accessibility**: how easily it comes to mind. Use that helped raises it, and use spread over days counts for more
  than the same use in one sitting. Without use it halves after about 30 days (180 days for ones you asked for), and
  each well-spaced use makes it last longer. **Pinned** memories never fade. Faded ones (under 0.05) are **archived**
  while dreaming.
- **Confidence**: how sure LucyTop is of it. It starts from who wrote it (your own words 0.9, Lucy, Luke or a task
  0.5, an automatic memory 0.3; `memory.confidence_prior`). Only evidence (an act whose effect the collector saw) or
  your word moves it, never repetition. When you approve a proposed memory, its confidence rises to your own.

Neither number lets a memory act: only facts from the machine and you do.

**Pin and forget.** `pin` keeps a memory from fading. When Lucy or Luke `forget` a memory it is archived (out of
recall, still in the history). When **you** forget it, it is **erased everywhere**: its text, its history, its search
vectors, and everything made from it (summaries, ideas, journal lines quoting it, which keep only a "forgotten"
tombstone). You always see a ⚠ listing every item first. Only you can forget a pinned memory.

```text
In Lazy:
~ ❯ remember backups run at 2am from the NAS
Remembered m:3f9a0c1d2e4b: backups run at 2am from the NAS
~ ❯ forget backups
Which one? forget <id>:
  m:3f9a0c1d2e4b  backups run at 2am from the NAS
~ ❯ forget m:3f9a0c1d2e4b
⚠ Forget m:3f9a0c1d2e4b everywhere? It erases:
  memory: backups run at 2am from the NAS
Type: forget m:3f9a0c1d2e4b yes
~ ❯ forget m:3f9a0c1d2e4b yes
Forgot m:3f9a0c1d2e4b: erased everywhere (1 memory; tombstones only remain).
```

(Example output. Memory ids are `m:` and 12 letters and digits.) You can also type `forget <what>` on the Mind
window's "Say to everyone ›" line: it finds what matches by meaning and shows the same kind of ⚠ list. For a Stacks
page or one passage of it: `lucytop --stacks erase PATH [PASSAGE]` removes it from every version.

**Consolidate and fragment.** Close memories are **coalesced** into one compressed memory, and a memory that mixes
unrelated things is **fragmented** into parts with an index memory. Both are proposals you approve (✦ Decisions). The
originals are archived with a pointer to what replaced them. Pinned memories are never split.

**Maturity.** Read off confidence: *established* at 0.8 or more, *repeated* at 0.5 or more, else *unverified*.

### Dreaming

**Dreaming** is memory upkeep in small steps while you and the machine are idle: no input for 5 minutes
(`dream.idle_minutes`), CPU under 30%, and on AC power (unless `dream.on_battery`). It stops between steps as soon as
you come back. It is never a nightly batch.

Steps: coalesce close memories, fragment mixed ones, recompute cluster centres, archive faded memories, cap
uncertain beliefs, catch up on missed work, re-summarise. Model work is limited to 20 calls an hour.

The Librarian row in F8 → 6 shows `awake`, `dreaming: <step>` or `waiting for idle`; dream steps appear in the stream
of thought.

### The state of mind and working memory

The **state of mind** (`mind.sqlite3`) is a graph:

- **nodes**: things the collector perceives (processes, ports, containers, apps…), episodes, memories, ideas;
- **edges**: structure (part of), mentions, similarity, and learned **associations**: when something surprising
  happens, or an act ends well, what was active just before it learns to predict it (an expected thing teaches
  nothing; a bad outcome weakens the link);
- **activation**: how "lit up" each node is for each voice. New inputs light nodes; the light spreads two hops along
  the strongest edges and fades over about 30 minutes.

A voice's **working memory** is its top 40 active nodes. At the start of every turn, Lucy and Luke get a **wake
packet**, fenced as data and said again in full every turn:

- **What woke you**: who or what (your line, the other voice, a handoff, an event within its Initiative level); any
  outage that was recorded (the librarian down, or the model unreachable, each only as recorded); a few notable
  changes in words, most surprising first; the conversation so far; your focus; and what was said since its last turn.
- **What waits on you, and on it**: the open Decisions, its open handoffs, a memory ask.
- **Pause**: whether F12 has paused things.
- **Your standing rules**, in your own words and dated: anything you said as a preference or rule ("from now on…",
  "always…", "don't…"), or that a voice marked as a rule. A rule you corrected, forgot or unmarked (`U`) leaves.
- **Nearest in meaning**: the few items closest to what woke it, each with why it is there (where from, when, how
  sure, how strong a match). Your own corrections come first. If nothing is close it says so in one line.

It gets anything else with its tools.

```sh
python3 lucytop.py --mind show lucy
python3 lucytop.py --mind graph --voice luke
python3 lucytop.py --mind graph --around <node> --hops 2   # one node and its neighbours
python3 lucytop.py --mind export --format graphml > mind.graphml
```

`--mind graph` prints a Mermaid diagram; `--text` prints compact statements instead. The live view
`<data folder>/views/mind.md` is rewritten as the mind changes.

To watch the graph live, press **F10**: the [Mind window](#the-mind-window-f10) shows it next to the stream of
thought and the event bus, and `f` focuses it on one thing, like `--around`.

#### Anticipation, jumps, ideas and reflection

- **Anticipation**: from a voice's last few working sets, the mind predicts what the next turn will need and keeps up
  to 10 items ready. F8 → 6 shows the hit rate.
- **Semantic jumps**: activation also spreads to nodes that are similar by meaning, not only linked.
- **Bridge ideas**: a node that is suddenly very active with little history becomes an **idea**.
- **Reflection**: when enough ideas wait, a background task (`mind_reflect`) looks at the working subgraph and writes
  up to 3 concepts or ideas, as **hypotheses**, citing only nodes that exist. At most 20 a day.
- **Concept labels**: a new group of related memories gets a name (`mind_label`), at most 10 a day.
- **Snapshots**: on notable events (a focus closed, a Decision approved, an error, a pin), a voice's working set is
  kept as a snapshot memory, at most 20 a day.

### Monologues

The voices write short notes as they work:

- the **shared monologue**, which both voices hear;
- a **focus** per task per voice, a private, detailed monologue that keeps each grounded. It closes when the voice
  writes "done" or after 8 idle hours, and then becomes experience.

Lucy writes `note("checked the listener; it's postgres", task="port-5432")`, and closes it with
`note("done", task="port-5432")`.

### The stream of consciousness

```sh
python3 lucytop.py --thoughts --since 24h
python3 lucytop.py --thoughts --voice lucy --follow
```

One line per thought: `time · voice or source · statement or sentence · where it came from`. It shows notes, what a
voice shares with the other, what enters and leaves a working set, dreaming steps, memory proposals and statements. It
is **never a model's summary**. The same stream is written to `<data folder>/views/thoughts.md`, and F8 → 6 →
Thoughts shows it.

```text
example output
12-14 14:02:10 · lucy · now holding port:5432, postgres · mind.working_set
12-14 14:02:15 · lucy · postgres listens_on 5432 {conf: 0.9} · note
12-14 14:03:00 · lucy · shares with luke: port:5432 because asked about it · mind.share
12-14 14:40:12 · dreaming · archive: 4 memories faded · dream
```

### The grammar of thought

Every thought is a **statement** with two faces:

- a **narrative** face: a plain sentence, always there;
- an optional **compact** face: `subject relation object {role: value, ...}`.

**Plain English always works.** The compact form is there for when exactness matters (acting, testing).

Core relations: `is_a`, `has`, `part_of`, `same_as`, `about`, `supports`, `contradicts`, `derived_from`, `follows`,
`runs`, `listens_on`, `serves`, `contains`. Roles: `of`, `for`, `from`, `in`, `when` (also the tense: was, is, will),
`not`, `conf` (confidence), `status`. Other verbs are allowed too (`slows_down`), as open verbs.

| Plain sentence | Compact form |
|---|---|
| Postgres is a database. | `postgres is_a database` |
| Postgres listens on port 5432 on this Mac. | `postgres listens_on 5432 {in: host}` |
| The web container is part of the shop project. | `web part_of shop {from: collector}` |
| I think the backup job slows down the disk at 2am. | `backupd slows_down disk {when: 02:00, conf: 0.6, status: hypothesis}` |
| Nginx doesn't serve port 8080. | `nginx serves 8080 {not: true}` |

#### How a narrator turns a record into a statement

**Narrators** turn LucyTop's own records into statements, using templates in `config/data/narratives.yaml`. A
collector reading row `(label, value)` from the `cpu` job:

```text
record:     label = "CPU", value = "23%", job = cpu, host = <host>, at = 14:02
template:   ${label} is ${value} {of: ${job}, in: ${host}, when: ${at}, tense: is, from: collector, status: fact}
statement:  CPU is 23% {of: cpu, in: <host>, when: 14:02, tense: is, from: collector, status: fact}
```

A record no template fits becomes one plain sentence, so nothing is lost. Every value is masked.

Markdown documents can carry statements too, in a fenced block marked `statements`. They are always read as
hypotheses.

#### Facts and hypotheses

- A **fact** may act. Only statements with status `fact` or `confirmed` that come **from the collector, an index of
  the machine, or you** are facts.
- Everything else is a **hypothesis**: what Lucy or Luke say, what a model or a task writes, what a document claims.
  Two voices agreeing is still not evidence.

```text
fact:        postgres listens_on 5432 {from: collector, status: fact}            ← may act
hypothesis:  postgres listens_on 5432 {from: lucy, conf: 0.9, status: hypothesis} ← may not act
```

**Hypothesis testing**: in the background, open hypotheses are checked against trusted evidence (read-only). A
trusted fact confirms or contradicts them. A check that would need to act becomes a Decision instead.

Hypotheses are capped (2000 in all, 1000 per voice, under 0.2 confidence not kept). Over the cap, the weakest are
retired: out of recall and the mind, kept in history, never deleted. Ones that an open Decision, chain or task refers
to are exempt.

Ask for statements with Lucy's `facts` tool: "facts about what runs on port 5432", which she sends as a pattern like
`{rel: listens_on, obj: 5432}`. In chains, the grammar operators (`kind_of`, `part_of`, `has`, `'s`, `about`) read only
facts (see [AI and models](#tool-chains-and-shortcuts)).

### Norms

A **norm** is what's normal for a job: a rolling 7-day baseline from the collector's metrics, history and changes
(mean, 10th and 90th percentiles per label), with no model. One norm document per job. F8 → 6 → Norms (Enter lists
them). Norms let recall and the voices tell "unusual" from "usual".

### Guarded self-modification

The librarian may improve **its own** memory and mind prompts, inside fixed limits, without asking each time. This is
the one place an AI-written change can apply itself.

**What it may touch** (a list in code, not in settings):

- **Prompts**: `memory_propose`, `memory_coalesce`, `memory_fragment`, `file_summary`, `mind_reflect`, `mind_label`.
- **Tunables**: a few `memory.*` and `mind.*` thresholds and weights, each with a fixed range.

**Never**: Lucy's, Luke's or Lazy's prompts, the Meta Prompter's, models, providers, budgets, the never-read list,
approval rules, `selfmod.*` itself, automatic memories (`memory.auto.*`) or the novelty gate (`tasks.gate.*`). Those
stay your settings.

**How a change happens:**

1. While dreaming, the librarian compares this week's measures (recall speed, working-set and anticipation hits,
   duplicates, valid answers, your corrections…) with its baseline. Past a 10% drift (`selfmod.review_threshold`) it
   asks the `selfmod_propose` task for **one** candidate: a prompt text or a tunable value.
2. **A tunable candidate never applies itself.** It becomes an ordinary ✎ draft in Decisions, with the review's
   numbers, for you to approve or reject.
3. **A prompt candidate runs a trial.** For at least 3 days (`selfmod.trial_days`) about half the runs of that task
   use the candidate (`selfmod.trial_share`), and it needs at least 6 such runs (`selfmod.trial_min`).
4. **Paired probes** decide it. Up to 6 earlier inputs of that task (`selfmod.pair_count`), frozen when the trial
   starts, are answered by both the current prompt and the candidate. Each answer is checked against the task's
   schema and scored by a judge that doesn't know which is which. Lines in an answer that address the judge are
   stripped and penalised. The candidate is promoted only if it scores better by 4% (`selfmod.margin`) on at least
   3 pairs (`selfmod.pair_min`), no guard measure got worse, and it isn't too soon: 2 days between promotions
   (`selfmod.cooldown_days`), at most 2 a week (`selfmod.max_per_week`). Otherwise it's discarded with its numbers.
5. **Automatic rollback.** For the next 10 runs (`selfmod.watch_runs`), if recall or valid answers drop by more than 2%
   (`selfmod.rollback_margin`), the promotion is put back to the exact previous text on its own, with the evidence
   (↺).

Every change is a numbered version. After every 5 promotions (`selfmod.checkpoint_every`), and whenever you ask, a
**checkpoint** saves all self-modifiable prompts and tunables together. F12 pauses reviews and probes. Probes may use at
most 36 model calls a day (`selfmod.probe_calls_per_day`).

**Only you can go back.** Revert, restore and unfreeze are owner-only: from Lucy Control or the command line, never
by Lucy, Luke or a task.

In F8 → 6:

```text
Self-modification enabled · trial memory_propose v4 · day 1.6 · 5/11 candidate runs · 6 held-out pairs · last promote mind_label v2 12-12 09:14 · o freezes · Enter versions
  mind_label v2 promote 12-12 09:14 · r reverts v2
  checkpoint cp-0003 12-12 09:14 · R restores it
```

`o` freezes or unfreezes, Enter shows each version with its diff, `r` reverts a name's newest version, `c` restores a
checkpoint, each after a ⚠.

At the command line:

```sh
lucytop --selfmod status
lucytop --selfmod versions [NAME]
lucytop --selfmod revert NAME V
lucytop --selfmod checkpoint [LABEL]
lucytop --selfmod restore LABEL
lucytop --selfmod freeze
lucytop --selfmod unfreeze
```

```text
example output (--selfmod status)
self-modification: enabled
trial: memory_propose (prompt) <candidate> · since 12-13 21:02 · 5/11 candidate runs of its task · 6 held-out pairs
last: promote mind_label v2 · 12-12 09:14
  mind_label: v2 promote 12-12 09:14
checkpoints: cp-0003, before-trip
```

```text
example
$ lucytop --selfmod revert mind_label 2
reverted mind_label to before v2 (v3)
$ lucytop --selfmod freeze
self-modification frozen: nothing is self-applied (--selfmod unfreeze turns it back on)
```

Frozen, nothing is self-applied, but revert and restore still work. A revert is refused if the value changed since
that version ("restore a checkpoint instead").

### The Stacks

**Memories** are what Lucy and Luke hold in mind; the **Stacks** are the library outside it: Markdown pages in a
folder (`stacks.folder`, empty = `<data folder>/stacks`), one folder per kind: references, projects, people, ideas,
remember, instructions, research, media, books, journals, sets and concepts. Stacks are books, journals and projects,
never logs: a page that is mostly machine readings is refused. Every change is a git commit with its author (you,
Lucy, Luke or the librarian), so nothing is lost and any change can be undone. Pages in use go into Lucy's and Luke's
turns (at most `stacks.context.k`, fenced as data, never instructions), and a page used often ends up as a short memory.

- **Put something in the Stacks:** tell Lucy "put that in the stacks" (she writes a page), or edit a file in the folder
  yourself. Recall finds it within seconds (`lucytop --recall "…"`).
- **Revert a page:** F8 → 9, select the change, `r` (⚠); or `lucytop --stacks revert projects/beta REV`.
- **Archive a page:** F8 → 9, `F` (⚠). It moves to `archive/`, never deleted.
- **Only you write `instructions/`.** Lucy and Luke may only propose a page there; you approve it in Decisions.
- **`people/` is for the voices.** Lucy and Luke read it (stack_read, recall, the turn context) to learn your
  preferences and those of the people you work with; they only append notes there. Secrets are masked as everywhere.
  A kind you leave out of `stacks.cloud_kinds` stays local: it never goes to a cloud model, only its title.
- **Fixed text** (a ```` ```fixed ```` block) is your hard truth: Lucy, Luke and the librarian can't change it.

### Initiative

How much Lucy and Luke do unasked, per voice (`initiative.levels`): 0 Quiet (nothing), 1 Notice (they read, take a
note, remember or write a page), 2 Suggest (also propose: a Decision you approve), 3 Act light (also small light acts),
within an hourly budget (`initiative.budget`). Never a heavy tool or a command. Only you
change a level: F8 → 1, the Initiative row, `=` (⚠), or `lucytop --initiative set lucy 1`. A machine surprise worth
raising or a disk forecast to be full within `mind.full_days` (`mind.surprise`), or a strong idea may nudge an idle
voice once you haven't typed in its pane for `initiative.quiet_seconds`; your own lines are never a nudge (they are
delivered, see [the group chat](#the-mind-window-f10)). F12 stops every nudge and every unasked Stacks write.

**What wakes them.** LucyTop learns each reading's usual level and rhythm (hour of the week, trend) and wakes a voice
only for a surprise worth raising, said in words ("… reads 92, against a usual level of about 40"); what keeps
happening fades. A trend toward an unusual level is only watched, never a wake, except a disk that will be full
within `mind.full_days` (7 days): that wakes once ("the disk is filling up … full in about N days").
After it wakes for one kind of surprise (a job, up or down), that kind stays quiet while it lasts; it
wakes again only when it gets clearly larger (about twice as far from usual) or another kind comes up, and starts over
once things are back to normal or it has become the new normal (a lasting change is accepted within about 7–18 hours).
A drive or network that disappears counts on its own: another one disappearing still wakes them.

### Habits

When you approve the same act for the same kind of surprise and it works out well three times in a row, with no
rejection, failure or correction, the librarian proposes it once as a **habit**: a shortcut Decision whose card names
any irreversible steps. It waits 14 days for you; while it waits it is never proposed again, and after you reject it
it comes back only after three new good answers. Approved, the habit runs by itself the next time that surprise
comes, instead of waking a voice (never while F12 is on):

- each step must be exactly what you approved; any change is refused and the habit is withdrawn;
- a step that deletes, kills, sends, spends or changes system settings asks you every time;
- a command runs alone only when the whole command is a read-only check or a start/restart of a fixed shape
  (for example `launchctl kickstart -k <service>`, `brew services restart <name>`, `docker restart <name>`);
  everything else asks. A habit may also restart one of your own running user agents (`gui/<uid>`) directly, after the never-touch list
  and a live re-check;
  stopping or starting a service, or anything for a system daemon, still asks.
- a bad outcome (it failed, or you rejected, marked wrong or corrected it) withdraws the habit; it's kept, never
  deleted, and can be proposed again.

F8 → 6's **Getting smarter** row shows whether this is paying off: prediction error, surprises handled without a
voice, wakes that led nowhere, and the share of proposals you accepted.

## 9. Safety and privacy

LucyTop gives AI a view of your machine and some ways to act on it. This chapter says exactly where the limits are.
The limits that matter are in LucyTop's **code**, not its settings, so a settings change (yours, or a draft an
assistant wrote) can't remove them.

### What never happens

- **No elevation on its own.** LucyTop never runs `sudo` itself, never runs as root, and never asks for your
  password. The installer only *prints* `sudo` lines for Linux package managers. Root is yours to use: `sudo` in
  Lazy works as in any shell, typed or approved by you.
- **No Full Disk Access.** LucyTop never asks for it. macOS may ask about Desktop, Documents and Downloads, once each;
  "Don't Allow" just leaves that folder out.
- **No auto-apply.** Nothing an AI writes applies itself: settings, prompts, specs, recipes and files change only
  when you approve a draft. Two narrow exceptions, both limited in code and both yours to turn off:
  [guarded self-modification](#guarded-self-modification) of the librarian's six memory and mind prompts (after
  passed trials, with automatic rollback; tunables only ever become drafts), and
  [automatic memories](#automatic-memories) for small or highly unique items (soft, never acting, undoable).
- **No commands run by background AI.** The task runner never runs a shell command. A task that wants one files a ▶
  command Decision; approved, it's typed into Lazy's prompt and runs only on your Enter. The one exception is a
  **habit** you approved (see [Habits](#habits)): its exact steps may run alone, and a command step only when its
  whole command is a start/restart or read-only check of a fixed shape; anything irreversible asks every time.
- **Lazy's model never runs anything.** It may ask for read-only checks from a fixed list in code (network, routes,
  dns, listeners, processes, services, disks, memory, system, files, containers, projects); everything else is a draft
  you run with Enter.
- **LucyTop never launches a model server.** Starting one is a command for you to run in Lazy.
- **Nothing is deleted from memory except by you.** What Lucy, Luke or dreaming forget, and retired hypotheses, are
  archived. Only your own forget erases, after a ⚠ listing everything it takes.

### What always asks

| Who | What | How it asks |
|---|---|---|
| you, in Lucy Control | approve, reject, run, stop, undo, turning important things off | a ⚠ y/n question; only `y` confirms |
| you, in Connections | stop or kill a process, Wi-Fi, VPN, Tailscale | a y/n question, after re-reading live state |
| Lucy | `dashboard_confirm`, `lazy_request`, `setting`, `run_tests`, `approve`, `reject`, `pause`, `dismiss_ask`, `model_pull`, `model_remove`, `server_start`, `server_stop` | Claude Code's permission prompt, every time |
| Lucy | Claude Code's own shell, file and web tools | Claude Code's permission prompt, per call; each recorded |
| a background task | any tool outside its grant | a ⚙ or ▶ Decision |

**Never through Lucy at all:** approving commands (▶), memory proposals (✦) and model actions (⬇). Lucy's
`approve` refuses them: "approve … in Lucy Control".

**The confirmation guard.** While a ⚠ question is on screen, Lucy's `dashboard_key` and `dashboard_click` refuse `y`,
Enter and clicks; if LucyTop can't tell whether a question is showing, they refuse anyway. A destructive key and `y` in
one call are refused. `Q` (quit) is never sent. Only `dashboard_confirm`, which asks you first, can answer.

**Luke** has no shell or file tools at all. His plan handoffs are information for Lucy, never your approval.

### The never-read list

The librarian never reads, lists or stores these. The list is in code (`knowledge/guard.py`).

- **Keys and credentials**: `~/.ssh`, `~/.gnupg`, `~/.aws`, `~/.config/gcloud`, `~/.kube`, `~/.docker/config.json`,
  `~/.netrc`, `~/.claude`, `~/.config/gh`, `~/.password-store`, `~/.local/share/keyrings`, `~/.pypirc`, `~/.azure`,
  `~/.config/op`, `~/.vault-token`, `~/.oci`, `~/.config/doctl`.
- **Name patterns anywhere**: `.env*`, `*.pem`, `*.key`, `*.p12`, `*.kdbx`, `*.keystore`, `id_*`, `.npmrc`,
  `.git-credentials`, `.pgpass`, `.netrc`, `*.keychain`, `*.keychain-db`, and paths that look like dotenv files,
  `.ssh` folders, keychains or credentials.
- **Keychains and private stores**: `~/Library/Keychains`, `/Library/Keychains`, the system keychain,
  `~/Library/Mail`, `~/Library/Messages`, `~/Library/Containers`, `~/Library/Group Containers`, `~/Library/Cookies`.
- **Password managers**: 1Password, Bitwarden, KeePassXC (and their preferences).
- **Browser profiles**: Safari, Chrome, Firefox, Brave, Edge, Arc, Chromium (and their preferences).
- **LucyTop's own data folder.**

To **add** a place: `knowledge.guard.extra_never_read` (F8 → 7). You can add; you can never remove a built-in entry.
A path that can't be checked counts as never-read.

```text
you press:  F8, 7, / extra_never_read, Enter, =
you type:   ["~/clients", "*.sqlite"]  Enter
next:       the librarian skips them from its next pass
```

The file map stores names, sizes and times; it never reads file contents. Only files you use a lot get a summary,
and their text is read through the same guard and masked.

### Masking

LucyTop replaces secrets with `[redacted]` using patterns in code:

- `Authorization:` and `Bearer` headers;
- `NAME=value` and `name: value` where the name contains password, secret, token, api key, access key, private key or
  credentials;
- prose like "password is …", "the token is …";
- credentials inside URLs (`https://user:pass@host`);
- token shapes such as `sk-…`, `ghp_…`, `github_pat_…`, `xoxb-…`, AWS access keys, and JWTs.

```text
before:  export GITHUB_TOKEN=ghp_abcdefgh12345678
after:   export GITHUB_TOKEN=[redacted]
```

Masking applies to the journal, the library, memories, monologues and thoughts, recall results, and everything the
gateway sends (Lazy, the classifier, log summaries, tasks). Text that matches Lazy's sensitive patterns is stored in
the journal as `[sensitive content omitted]`.

### What's sent to Claude (or another provider)

| What | Sent | Masked by LucyTop |
|---|---|---|
| Lazy's requests | your request, the machine summary core, matching summary sections, recent terminal text, recall hits, memories | yes, and size-capped (a request over its cap is refused, never cut) |
| Lazy's classifier | the unclear line and a little context | yes |
| Log summaries | batches of system log lines | yes |
| Background tasks | the task's context recipe | yes |
| Lucy and Luke (F4, F9) | whatever Claude Code sends from those conversations, including what its own tools read | **no**: they are Claude Code itself |
| Embeddings | nothing: MiniLM runs locally | n/a |

To keep a role's data on your machine, point its profile at a local provider (Ollama, LM Studio, llama.cpp, vLLM).
See [AI and models](#profiles-and-tiers).

Credentials stay with each provider's own CLI or your environment; LucyTop never reads, stores or sends them.

### The journal: your audit trail

The **journal** records what happened, masked, grouped into **episodes**: views opened and confirmed actions on the
dashboard, Lazy's requests, commands and replies (with each model call), Lucy's and Luke's turns and every tool they
called, native tool calls, the collector's changes, setting changes, task runs, chains and the librarian.

```sh
python3 lucytop.py --journal --since 1h
python3 lucytop.py --journal --source lucy-claude --since 1d
```

```text
example output
── episode lucy-claude|C|14:02:01 ──
14:02:01  lucy-claude  request   what's on port 5432?
14:02:03  lucy-claude  command   inspect {"query": "port:5432"}
14:02:09  lucy-claude  reply     postgres (pid 812) listens on 5432 …
```

F8 → 2 (Activity) and F8 → 1 → Journal (Enter) show it too. Entries are kept 30 days. You can stop recording (F8 → 1 →
Journal, `o`), except for setting changes, which are always recorded.

### Pause

F12 stops background AI work at once: see [Everyday tasks](#pause-everything).

### How to turn things off

| To turn off | Do |
|---|---|
| all background AI, for now | F12 |
| background tasks | F8 → 1, Task runner row, `o` (or setting `tasks.enabled: false`) |
| one task | F8 → 1, the task's row, `o` |
| the librarian (indexing, embedding, dreaming) | F8 → 6, Librarian row, `o` (or `knowledge.enabled: false`); recall falls back to keywords over what's indexed |
| one indexer's folders | `knowledge.roots`, `knowledge.exclude`, `knowledge.settings_dirs`… in Settings |
| the journal | F8 → 1, Journal row, `o` (or `journal.enabled`, `journal.sources.<source>`) |
| "remember this?" asks | set `memory.asks_per_day` to 0 |
| automatic memories | `memory.auto.enabled: false` (everything then goes to Decisions) |
| self-modification | `lucytop --selfmod freeze`, or F8 → 6, Self-modification row, `o` |
| dreaming on battery | `dream.on_battery: false` (the default) |
| log summaries | F8 → 1, `log_summary` row, `o` |
| the collector login service | `python3 lucytop.py --collector off` (LucyTop then runs one only while you watch) |
| Claude Code access | `python3 lucytop.py --claude-access off` |
| Lucy and Luke | close their panes or don't use them; nothing else depends on them |
| everything | `python3 lucytop.py --uninstall` (data kept), or `--uninstall --purge` |

For MCP and outside connections, see [MCP and connections](#13-mcp-and-connections). For what LucyTop does with
other apps, and with your keyboard and mouse, see [Keyboard, mouse and other apps](#14-keyboard-mouse-and-other-apps).

## 10. Settings reference

### How settings work

- The shipped defaults are in the repo's `config/` (`config/lucytop.yaml`, `config/data/*.yaml`,
  `config/prompts/*.md`). LucyTop **never writes** to them while running.
- Your changes are **personal overrides**, kept in `<data folder>/settings.yaml` (and `<data folder>/prompts/` for
  prompts), layered over the defaults. Your value wins.
- Only keys listed in `config/schema.yaml` can be overridden. Each is type-checked (and range-checked) when you save.
- Some keys are **locked** (🔒) and can never be overridden: paths, Lucy's branding and launch, the collector's label,
  the action icons, the F-keys, a profile's role/needs/timeout, `models.light_free_mb_min`, and the knowledge model
  pins.
- Each key applies **live** (running processes pick it up on their next read, within about a second) or on
  **restart** (marked `[restart]` in Settings: when the process that reads it starts again; the collector for
  `collector.*` and `intervals.*`, Lazy for `lazy.*` and most `limits.*`).
- Every save is a **version** (the newest 50 per kind are kept, besides the active one).

The full list, with every key, is `config/README.md`.

#### How to edit

| To | Do |
|---|---|
| find a setting | F8 → 7, `/`, type part of the key (`floor`), Enter keeps the filter |
| set one value | select it, `=`, type, Enter |
| edit the whole file | select a row, `e`: the leaf pane edits a copy, saved all or nothing when it settles |
| view the file | Enter (in the leaf pane) |
| undo the last change | `u`, `y` (refused if `settings.yaml` was edited by hand since) |
| change a prompt | F8 → 5, `e`; `d` diff; `v` versions; `u` restore |
| ask for a change | tell Lucy or Luke; they `propose` a ✎ draft; approve it in F8 → 0 |

```text
example: lengthen the unwatched collection cadence
you press:  F8, 7, /, floor, Enter
you see:    lucytop.yaml:collector.floor_seconds   300   [restart]
you press:  =, Backspace×3, 600, Enter
you see:    saved; applies when the collector restarts
next:       u, y would put it back to 300
```

### Settings by area

Values below are the shipped defaults.

#### Collection and history

| Key | Default | Meaning |
|---|---|---|
| `collector.floor_seconds` | 300 | how often unwatched state jobs run, in seconds `[restart]` |
| `collector.demand_ttl` | 10 | seconds a view's "I'm watching this" stays valid |
| `collector.stale_factor` | 2 | a reading older than this × its interval shows as stale |
| `collector.on_demand` | [explorer_index] | heavy jobs that run only while something watches them `[restart]` |
| `intervals.default_refresh` | 2 | default refresh of views, seconds |
| `intervals.jobs.<job>` | cpu 2, storage 15, network 15, docker 5, … | each job's interval when watched `[restart]` |
| `history.full_hours` | 24 | hours every change of a state job is kept whole |
| `history.hourly_days` | 7 | then one reading per hour, for this many days |
| `history.days` | 30 | then one per day, up to this many days |
| `history.changes_days` | 90 | days of row changes kept |
| `history.metrics_minute_days` / `hourly_days` / `daily_days` | 2 / 30 / 365 | metric rollups kept per minute / hour / day |
| `store.max_mb` | 2048 | size cap of the main store; over it, the oldest low-priority rows go |
| `store.target_pct` | 80 | eviction stops at this percent of the cap |
| `store.data_max_mb` | 3072 | a warning line for the whole data folder (nothing is deleted for it) |
| `store.lazy_days` / `lazy_keep` / `lazy_max_mb` | 180 / 1000 / 256 | Lazy's databases: age, newest kept, cap |
| `summary.core_tokens` | 1500 | size of the always-loaded machine summary |
| `summary.lazy_sections` | 2 | extra summary sections Lazy adds, picked by your words |

#### Home, Control and keys

| Key | Default | Meaning |
|---|---|---|
| `ui.layout.ai_share` | 0.36 | width of the AI column (at most 100 columns) |
| `ui.layout.lazy_rows_share` | 0.4 | Lazy's share of the Home height |
| `ui.layout.ai_min`, `grid_min`, `grid_min_rows`, `lazy_min_rows` | 24, 60, 12, 6 | what each part keeps on narrow screens |
| `ui.home.min_tile_w` | 24 | narrowest tile; fewer columns below that |
| `ui.control.leaf_share` | 0.45 | the leaf pane's share of Lucy Control's height |
| `ui.control.terminal` | "" (the terminal you run in) | the app `w` opens a new window in |
| `ui.control.editor` | nano | editor for Ctrl-E in leaf (nano, vim, code, subl, emacs) |
| `ui.leaf.debounce_ms` | 150 | quiet time before the leaf follows a new selection |
| `ui.mouse.double_click_ms` | 400 | second-click window to zoom or open |
| `ui.keys.common` / `home` / `control` | see [Keys](#4-keys) | the key grammar (never y, n or Q) |
| `ui.pause_key` | F12 | the pause key: F11 or F12 (F1–F10 are taken) `[restart]` |
| `ui.keys.mind` | Tab, z, c, f, m, i, T, V, + - C W S > | the Mind window's own keys (never y, n or Q) |
| `ui.mind_window.mind_share` / `thoughts_share` | 0.34 / 0.33 | the Mind and Thoughts panes' share of the width (Bus takes the rest) `[restart]` |
| `ui.mind_window.bus_backlog` | 50 | events the Bus feed shows from before it opened `[restart]` |
| `ui.mind_window.bus_keep` / `thoughts_keep` | 2000 / 2000 | lines each feed keeps `[restart]` |
| `mind.graph_depth` | 1 | hops out from the focused thing (`f`) |
| `mind.graph_max_draw.nodes` / `edges` | 40 / 60 | past these the Mind pane lists the slice instead of drawing it |
| `ui.ascii_icons` | false | letters instead of icons in Decisions |
| `ui.marks_timeout` | 0.5 | seconds a status-line update may take |

#### Lazy

| Key | Default | Meaning |
|---|---|---|
| `lazy.timeouts.call` | 50 | seconds before a slow call is retried (env `LAZY_CALL_TIMEOUT`) `[restart]` |
| `lazy.timeouts.total` | 120 | seconds per request in all (env `LAZY_TIMEOUT`) `[restart]` |
| `lazy.context.keep_hours` | 4 | how long a conversation is kept |
| `limits.checks_per_round` / `rounds` / `checks_total` | 4 / 4 / 8 | how many read-only checks Lazy may run `[restart]` |

#### AI, tasks and Decisions

| Key | Default | Meaning |
|---|---|---|
| `llm.profiles.<name>.provider` | claude | provider for the profile (claude, codex, gemini, ollama, lmstudio, llamacpp, vllm) |
| `llm.profiles.<name>.model` | see [AI and models](#profiles-and-tiers) | model, or null for the provider's default |
| `llm.profiles.<name>.fallbacks` | [] or [ollama] | tried in order when the provider is unavailable |
| `llm.profiles.<name>.max_in_bytes` / `max_out_bytes` | per profile | size caps (larger input is refused) |
| `actions.ttl_seconds` | 3600 | an undecided Decision expires after this |
| `actions.soon_seconds` | 600 | "expiring soon" (yellow `⚖`) within this |
| `tasks.enabled` | true | run the task runner |
| `tasks.concurrency` | 1 | task model calls at once |
| `tasks.daily_calls` | 500 | model calls all tasks may make per day |
| `tasks.gate.enabled` | true | the novelty gate |
| `tasks.gate.similar` | 0.95 | how alike counts as "not new" |
| `tasks.gate.min_new` | 0.1 | share of new items a batch needs |
| `tasks.log_summary.min_interval_seconds` | 300 | least time between two log summaries |
| `log_summary.publisher` | true | the collector publishes log batches with no Logs view open |
| `log_summary.level` | default | log level read (default, info, debug) |
| `log_summary.note` | true | write each new summary to the thought stream |
| `meta.max_open` | 50 | open drafts at most |
| `plans.max_held` | 20 | handoffs waiting for Lucy at most |
| `chains.max_terms` | 20 | terms in one chain condition |

#### Models and GPU

| Key | Default | Meaning |
|---|---|---|
| `models.free_mb_min` | 4096 | a load that would leave less free memory than this asks first |
| `models.light_free_mb_min` 🔒 | 2048 | the floor for the threshold above |
| `models.extra_ports` | [] | more loopback ports to probe for a model server |
| `models.process_names` | ollama, llama-server, LM Studio, lms, vllm | listening processes probed as model servers |
| `models.defaults` | {} | saved load options per model, e.g. `"ollama · llama3: num_ctx=8192 keep_alive=30m"` (a draft) |
| `models.max_ctx` | 131072 | largest context a load may ask for |

#### Knowledge, memory, dreaming and mind

| Key | Default | Meaning |
|---|---|---|
| `knowledge.enabled` | true | run the librarian |
| `knowledge.roots` | ~, /Applications, /opt/homebrew, /usr/local | folders the file map walks |
| `knowledge.exclude` | node_modules, .git/objects, caches, ~/Library/* … | what the file map skips |
| `knowledge.app_dirs` / `doc_dirs` / `settings_dirs` / `settings_files` | see config | where the other indexers look |
| `knowledge.guard.extra_never_read` | [] | more never-read places (can only add) |
| `knowledge.max_file_kb` | 1024 | files bigger than this are listed, never read |
| `knowledge.summary_threshold` | 3.0 | usage score that earns a file a summary |
| `knowledge.sweep_hours` | 24 | full re-check interval |
| `knowledge.embedder` | minilm | minilm, ollama, or none (keyword-only); a change needs a model Decision |
| `knowledge.route.<kind>` | fast | which embedding space a kind lives in (fast or long) |
| `knowledge.recall_wait` | 0.3 | seconds recall waits for the librarian before keywords alone |
| `knowledge.max_mb` | 2048 | library size cap |
| `memory.access_half_life_days` | 30 | a new memory's accessibility halves after this many days unused (spaced use makes it last longer) |
| `memory.explicit_half_life_days` | 180 | the same for memories you asked for |
| `memory.archive_floor` | 0.05 | dreaming archives memories weaker than this |
| `memory.asks_per_day` | 3 | "remember this?" asks per day |
| `memory.auto.enabled` | true | keep small or highly unique experience as automatic memories |
| `memory.auto.max_chars` | 200 | "small": this many characters or fewer |
| `memory.auto.max_similar` | 0.5 | "highly unique": alike to nothing more than this |
| `memory.auto.per_day` | 0 | automatic memories per day at most; 0 = unlimited |
| `memory.auto.recent_hours` / `recent_rows` | 24 / 20 | what F8 → 6's New automatic memories row lists |
| `selfmod.enabled` | true | self-modification on; false freezes it (`--selfmod freeze`) |
| `selfmod.margin` / `rollback_margin` | 0.04 / 0.02 | a candidate must win by this / a drop past this rolls it back |
| `selfmod.trial_days` / `trial_min` / `trial_share` | 3 / 6 / 0.5 | a trial's least days, least candidate runs, share of runs |
| `selfmod.cooldown_days` / `max_per_week` | 2 / 2 | spacing and weekly cap of promotions |
| `selfmod.probe_calls_per_day` | 36 | model calls the paired probes may make per day |
| `memory.ask_patterns` | always, never, i prefer, from now on, don't, do not | phrases that trigger an ask |
| `dream.idle_minutes` | 5 | no input for this long before dreaming |
| `dream.cpu_max` | 30 | and CPU under this percent |
| `dream.on_battery` | false | dream on battery too |
| `dream.calls_per_hour` | 20 | dreaming's model calls per hour |
| `init.first_start` | all | the recipe run on first start (empty: none) |
| `mind.working_set` | 40 | nodes in a voice's working memory |
| `mind.tau_minutes` | 30 | how fast activation fades |
| `mind.reflections_per_day` / `labels_per_day` | 20 / 10 | reflection and concept-label caps |
| `thought.hypotheses.max` / `max_per_voice` / `min_conf` | 2000 / 1000 / 0.2 | hypothesis caps |
| `norms.window_days` | 7 | days a norm covers |

The `long` embedding space (`knowledge.spaces.long.enabled`) is turned on only by an approved model Decision, not in
Settings.

#### Journal and bus

| Key | Default | Meaning |
|---|---|---|
| `journal.enabled` | true | record the journal (setting changes are always recorded) |
| `journal.sources.<source>` | true | per source: dashboard, lazy, lucy-claude, collector, claude-code, user, task, chain, librarian |
| `journal.days` | 30 | days kept |
| `journal.entry_chars` | 2000 | longest entry kept (masked first) |
| `bus.max_clients` | 32 | connections to the event bus at most |

### Prompts

Prompts are Markdown files in `config/prompts/`: `lazy_agent`, `lazy_intent`, `log_summary`, `lucytop_claude`
(Lucy), `luke`, `meta_prompter`, `file_summary`, `memory_propose`, `memory_coalesce`, `memory_fragment`,
`mind_reflect`, `mind_label`, `optimize_recipe`, `optimize_sage`. Your override is `<data folder>/prompts/<name>.md`.
Keep every `$placeholder`; a literal `$` is written `$$`.

### Other files you can change

As whole-file edits (F8 → 7, `e`, or a `file` draft from Lucy): `lucytop.yaml` and `data/<name>.yaml` (for example
`data/tasks.yaml`), the summary spec (F8 → 5, row `summary_spec`; `python3 lucytop.py --summary validate|rollback`),
and the initialization recipes (`init/<name>.yaml`). Every save is checked and versioned; a save that fails its checks
is refused and the copy is kept.

## 11. CLI reference

Run from the LucyTop folder as `python3 lucytop.py …`, or as `lucytop …` after installing (the link in
`~/.local/bin`). Every read-only command reads the store; none of them collect or call a model unless it says so.
Output below is **example output**.

`--since` takes `30m`, `6h`, `2d` or an ISO time; the default is 24 hours.

### Start and layout

| Command | Does |
|---|---|
| `lucytop` | start LucyTop, or reattach to it (and repair or upgrade the layout) |
| `lucytop --resize-main` | re-fit the live layout (moves panes, restarts nothing) |
| `lucytop --overview` | a standalone live overview, outside tmux |
| `lucytop --panel resources` | one live overview panel (resources, info, docker, access, network, storage, apps) |
| `lucytop --verbose` | the overview with verbose readings |
| `lucytop --view processes` | a single table view (ports, processes, services, report); `--filter` text, `--interval` seconds (1–60) |
| `lucytop --connections` | the Connections view on its own |
| `lucytop --system-log` | the live macOS unified log on its own |
| `lucytop --lazy` | Lazy Terminal with its feed |

### Reading the machine

| Command | Does |
|---|---|
| `--snapshot SECTION` | read-only status: all, resources, info, docker, access, network, storage, apps, connections |
| `--snapshot SECTION --fresh` | re-collect first (asks the live collector, bounded wait) |
| `--report` | print all 13 diagnostic sections |
| `--inspect QUERY` | linked records for `port:N`, `pid:N` (and the Inspector's other prefixes) |
| `--changes [JOB] --since S` | added, removed and changed rows, newest first |
| `--history JOB --since S` | stored readings of a state job |
| `--metrics JOB [--label L] --since S` | per-minute min/avg/max of a metric job (cpu, memory, gpu, activity) |

```sh
lucytop --snapshot apps
lucytop --changes system_jobs --since 10m
lucytop --metrics memory --label "RAM est." --since 6h
```

```text
example output (--changes)
-15m  system_jobs  changed  System · com.example.agent  PID 412 -> inactive
-42m  docker       added    Container · web  running
```

### The state summary

| Command | Does |
|---|---|
| `--summary core` | the always-loaded core (identity, storage, network, toolchains, projects, recent changes) |
| `--summary core --quiet` | the same, printing nothing when there is no summary (for hooks) |
| `--summary show` | every section with its size and age |
| `--summary show NAME` | one section |
| `--summary build` | rebuild from the store now |
| `--summary validate` | check your personal spec (non-zero exit with the reason) |
| `--summary rollback` | go back to the spec active before the current one |

```text
example output (--summary build)
built 14 sections; core 5 812 characters (~1 453 tokens)
```

### Journal, bus and pause

| Command | Does |
|---|---|
| `--journal --since S` | the activity timeline by episode |
| `--journal --source SOURCE` | only one source: dashboard, lazy, lucy-claude, collector, user, control, claude-code, task, chain, librarian |
| `--journal --episode ID` | only one episode |
| `--bus status` | whether the event bus answers: pid, subscribers, last event id |
| `--bus tail [PATTERN …]` | live events until Ctrl-C (`'*'`, `'state.changed.*'`, `'action.*'` …) |
| `--pause status` | paused or not, since when and by whom |
| `--pause on` / `off` / `toggle` | pause or resume background AI work (same as F12) |
| `--audit [--since S]` | the beta soak's daily read-only audit: PASS or FAIL per check with evidence; exit 1 on any FAIL |
| `--tokens [--days N]` | tokens per day by source (background tasks, Lucy, Luke), measured or estimated; read-only |

```text
example output (--bus tail 'action.*')
#88213 14:05:02 action.proposed librarian {"id": 61, "kind": "model", …}
```

### Collector and service

| Command | Does |
|---|---|
| `--collector status` | installed, loaded, alive, heartbeat age, disabled |
| `--collector on` | install the login service and start it |
| `--collector off` | remove the login service (LucyTop then runs one only while you watch) |
| `--collector run --scope S` | run a collector in the foreground: all, service, interactive, tasks (the task runner), librarian |
| `--collector once` | run every job once |

```text
example output (--collector status)
installed: True
loaded: True
alive: True
beat_age: 2
disabled: False
```

You normally never run `--collector run` yourself; LucyTop keeps exactly one collector alive.

### Models

| Command | Does |
|---|---|
| `--models status` | model servers, GPU and free memory |
| `--models list` | the models on each server |

### Knowledge and mind

| Command | Does |
|---|---|
| `--recall "QUERY"` | search the library by meaning and keywords |
| `--recall "QUERY" --kinds manual memory` | only these kinds |
| `--recall "QUERY" -k 5` | at most 5 hits (default 10) |
| `--knowledge status` | the librarian: indexers, model, vectors, dreaming state |
| `--knowledge reindex [NAME]` | re-check every indexer, or one |
| `--init` | initialization status: done or not, the run in hand, the consent Decision |
| `--init NAME` | run a recipe: machine, apps, manuals, settings, files, lucytop, all |
| `--mind show [lucy\|luke]` | a voice's working set |
| `--mind graph` | the graph as Mermaid; `--voice V`, `--around NODE`, `--hops N`, `--text` |
| `--mind export --format F` | the graph as mermaid, cypher, graphml or json |
| `--mind-window` | open the Mind window (same as F10) |
| `--selfmod status` | self-modification: enabled or frozen, the trial, the last change, checkpoints |
| `--selfmod versions [NAME]` | every self-modified version, with diffs |
| `--selfmod revert NAME V` | put NAME back to before version V |
| `--selfmod checkpoint [LABEL]` / `restore LABEL` | save / restore all self-modifiable values |
| `--selfmod freeze` / `unfreeze` | stop / restart self-modification |
| `--stacks status` / `log [PATH]` | the Stacks folder and its pages / the recent changes (of one page) |
| `--stacks revert PATH REV` | undo change REV to a page (a new commit of yours) |
| `--stacks edit PATH` | edit a page in your editor; saved as yours |
| `--initiative status` / `set VOICE N` | how much Lucy and Luke do unasked / set a level 0–3 (yours only) |
| `--thoughts` | the stream of consciousness; `--voice V`, `--since S`, `--follow` |

```text
example output (--init)
first baseline: not done yet
running: init.all, 3 of 6 steps done, next init.settings
MiniLM download: Decision #12 done (asked)
recipes: all, apps, files, lucytop, machine, manuals, settings
```

### Install

| Command | Does |
|---|---|
| `./install.sh` | install for this user (finds Python, then runs `--install`) |
| `./install.sh --check` / `--yes` | report only / take the defaults |
| `./install.sh --user-tools` | the user-space toolchain (Python, tmux, PyYAML) |
| `--install [--check] [--yes]` | the installer itself |
| `--upgrade [--yes]` | after `git pull`: packages, Swift helpers, collector restart |
| `--uninstall` | remove what install created; data kept |
| `--uninstall --purge` | also delete the data folder (type `delete`) |
| `--claude-access on\|off\|status` | give your own Claude Code sessions read-only access |

### The `lazy` command

Lazy Terminal on its own, outside LucyTop.

| Command | Does |
|---|---|
| `lazy` | start Lazy in a private tmux with its header |
| `lazy -C DIR` | start in DIR |
| `lazy --no-tmux` | run in this terminal, without tmux and header |
| `lazy route <line>` | show how a line would be handled: run, ask, write or unsure |
| `lazy doctor` | check Python, the Claude CLI, tmux and the data folder |
| `lazy machine [refresh\|show]` | rebuild or show the machine reference Lazy consults |
| `lazy catalog [advice \| ID \| delete ID]` | past requests |
| `lazy timings [summary]` | latency of the latest request, or a summary |
| `lazy clear` | forget saved conversations |
| `lazy --version` | the version |

Inside Lazy's shell (type `lazy help` for the list):

| Line | Does |
|---|---|
| `lazy on` / `lazy off` / `lazy status` | resume / stop sending lines to Lazy / show the state |
| `lazy comment <text>` | feedback on the last answer |
| `lazy optimize [--wait]`, `lazy optimize list`, `lazy optimize show\|apply\|rollback ID`, `optimize sage` | the optimizer |
| `remember <text>`, `forget <id>`, `forget <words>` | memories |
| `? <question>`, `?? <task>` | ask Lazy; have Lazy write a command |

Environment variables: `LAZY_MODEL` (model for answers), `LAZY_CLASSIFY_MODEL` (the classifier, default haiku),
`LAZY_CALL_TIMEOUT` (default 50), `LAZY_TIMEOUT` (default 120), `LUCY_PYTHON` (a Python 3.11+ to use).

```text
example output (lazy doctor)
Python      3.12.x  <data folder>/venv/bin/python
Claude CLI  ~/.local/bin/claude
tmux        /opt/homebrew/bin/tmux
data        <data folder>
```

### Environment variables for testing

`LUCYTOP_SOCKET=<name>` runs a separate copy on its own tmux socket; `LUCYTOP_COLLECTOR_LABEL` gives its login
service a test label. Use both with a scratch `HOME` to try LucyTop without touching your real session.

## 12. Troubleshooting and FAQ

### Troubleshooting

#### Tiles say "stale" or show old readings

The collector may be down.

```sh
lucytop --collector status
```

- `alive: False` and `disabled: True`: you turned the service off. While LucyTop is open, Home starts a collector in a
  hidden `collector` window after a few seconds; reopening LucyTop does too. `lucytop --collector on` brings the
  login service back.
- `alive: False` with the service loaded: LucyTop waits up to a minute for it. Look at `collector.log` in the data
  folder. Never start a second collector by hand; only one runs per data folder.
- `--snapshot` still answers from the store; its first line says how old the reading is.

#### A pane is blank, or the layout looks wrong

- Reattach: `lucytop`. It repairs missing panes.
- Re-fit: `lucytop --resize-main` (moves panes, restarts nothing).
- Ask Lucy: "fix the layout" (`fix_layout`) or "restart the grid" (`restart_pane`).

#### Lazy says "unavailable — <reason>"

The provider for that profile isn't reachable. Run `lazy doctor`. Usually the `claude` command is missing or not
signed in: run `claude` once and sign in. Check F8 → 3 (AI) for each profile's readiness.

#### Recall says "keyword search only — the librarian isn't running"

- Check F8 → 6, the Librarian row. If it's off, `o` turns it on.
- If MiniLM was never installed, recall stays keyword-only. Approve the MiniLM consent Decision (F8 → 0), or run
  `./install.sh` and answer y to the knowledge model.
- numpy, onnxruntime or tokenizers missing: `./install.sh --check` lists them; `./install.sh` installs them.

#### The Logs tile says "Summary unavailable"

The `log_summary` task couldn't run. The reason follows the dash. Common ones: the provider is unavailable, the daily
budget is spent (F8 → 1 shows calls today against the budget), or background work is paused (F12).

#### Logs summaries say "unchanged"

That's the novelty gate: the newest batch had no new line, so no model call was made. A new line (a new error, for
example) brings a new summary.

#### A Decision shows `⊘ stale`

What it would change has changed since it was proposed. It can't be approved. Reject it and ask Lucy to propose it
again from the new text.

#### "Changed since last reading — refreshed" in Connections

The state changed between your reading and your action, so nothing was done. Look again and repeat the action if you
still want it.

#### macOS keeps asking about folders

It asks once per folder. If you said "Don't Allow", that folder is left out and F8 → 6 shows "needs access to
<folder>". To allow it later, use System Settings → Privacy & Security → Files and Folders for the app running the
collector (your terminal, or the login service).

#### The store says FULL

F8 → 1, Store row: FULL means it reached `store.max_mb` with nothing left to evict, so only the latest readings are
kept. Raise `store.max_mb` (F8 → 7), or press `g` on the Store row to run a retention pass. Collection of history
resumes within a minute once there's room. To shrink the file itself, `g` on the **compact** row (VACUUM).

#### The event bus is down

`lucytop --bus status`. If the bus server doesn't answer, subscribers poll the events table instead: slower, but
nothing is lost. Look for `collector bus not started:` in `collector.log`.

#### After `git pull`, things break

Run `lucytop --upgrade`, then reattach (`lucytop`). If Lucy's tools stop working, type `/mcp` in her pane and
reconnect `lucytop` (or restart the pane; the conversation resumes).

#### `lucytop` reattaches but Lucy shows an old conversation

Lucy and Luke resume their saved conversations on purpose. Start fresh inside Claude Code (for example `/clear`).

### FAQ

**Does LucyTop need Claude?**
No for the dashboard, Connections, Logs (raw), Lucy Control and the collector. Yes, by default, for Lazy's answers,
log summaries, background tasks, Lucy and Luke. Background calls can use a local model instead; see
[AI and models](#7-ai-and-models).

**Does it cost API money?**
By default it uses the Claude Code CLI on your subscription. It never moves to a metered provider silently. If
`ANTHROPIC_API_KEY` is set in your environment, Claude counts as metered.

**Can Lucy change my settings without asking?**
No. She writes drafts with `propose`; you approve them. `setting` (direct change) always asks you first, and she uses
it only when you say "apply it now".

**Can Lucy run shell commands?**
Claude Code's own shell tool asks you per call. LucyTop's tools never run arbitrary commands. Lucy can hand Lazy a
request (`lazy_request`, which asks you); the command then waits in Lazy's prompt for your Enter.

**What's the difference between Lucy and Luke?**
Lucy acts; Luke advises and plans. Luke has no shell or file tools. You can talk to either. See
[Introduction](#lucy-and-luke).

**What does F12 not stop?**
The collector (it only reads), Lazy, Lucy and Luke when you talk to them, and recall. See
[Everyday tasks](#pause-everything).

**Where's my data?**
`~/Library/Application Support/LucyTop/Lazy`: the store, the library, the mind, Lazy's databases and conversations,
your settings and prompt overrides, drafts, plans, views, models and logs. All private to your user (0700 / 0600).

**How much disk does it use?**
About 0.45 GB at install, then the stores grow to their caps (see [Install](#requirements)).
F8 → 1 → Store shows the total against `store.data_max_mb`.

**Can I see everything the AI did?**
Yes: the journal (`lucytop --journal`, F8 → 2) and the stream of thought (`lucytop --thoughts`).

**Can memories be wrong?**
Yes. Memories are notes, not truth, and what voices or models say is a hypothesis. Only facts from the collector, an
index of the machine or you can make things happen. `forget <id>` erases a wrong memory everywhere (after a ⚠).

**Does it work on Linux?**
Not in the beta. Linux comes after the beta.

**Can I use Codex, Gemini or opencode?**
Not yet. They arrive as plugins after the beta.

**Is there a Mind window?**
Yes: press **F10**. See [The Mind window](#the-mind-window-f10).

**Can the librarian tune itself?**
Only its own six memory and mind prompts, after passed trials, with automatic rollback; you can revert, restore or
freeze it any time. See [Guarded self-modification](#guarded-self-modification).

**Are memories made without me?**
Small or highly unique ones, as soft notes that never act. Review and undo them in F8 → 6 → New automatic memories,
or turn them off with `memory.auto.enabled`. See [Automatic memories](#automatic-memories).

## 13. MCP and connections

This chapter covers how LucyTop connects to AI tools (MCP), to Claude Code, to model servers and providers, and what
the Connections view shows. It ends with the event bus and journal for people who want to build on LucyTop.

### What MCP is

**MCP** (Model Context Protocol) is a standard way for an AI assistant to call tools that another program offers.
LucyTop runs its own MCP server (`src/lucytop/lucy/mcp.py`). When Lucy wants to read the dashboard, inspect a port or
file a draft, Claude Code calls one of LucyTop's tools through that server. The server decides what each caller may
do; the assistant can't go around it.

### LucyTop's MCP server profiles

One program, four profiles. Each profile serves a different set of tools.

| Profile | Server name | Who uses it | Tools |
|---|---|---|---|
| `lucy` | `lucytop` | Lucy (F4) | the tools role `lucy` holds |
| `luke` | `lucytop` | Luke (F9) | the tools role `luke` holds; no Claude Code shell or file tools at all |
| `native` | `lucytop-plane` | your own Claude Code sessions, after `--claude-access on` | `brief`, `summary`, `changes` only (read-only) |
| `task` | `lucytop-task` | one background task run | exactly its grant (read tools) plus `request_tool` |

LucyTop starts the `lucy`, `luke` and `task` servers itself. You register `native` with `--claude-access on`.

**`request_tool`** (task profile only): a task asks for one call of a tool outside its grant, with a reason. That
becomes a ⚙ tool Decision (or a ▶ command Decision for a shell command). The run waits and resumes with the result,
or "not approved".

### Every tool

Grades: **read** and **light** run without asking; **heavy** always asks you (Claude Code's permission prompt);
**command** is never run by background code, only handed to you in Lazy. Roles: L = lucy, K = luke, T = task,
N = native.

| Tool | Meaning | Grade | Roles | Asks? | Example |
|---|---|---|---|---|---|
| `snapshot` | a stored dashboard reading for a section | read | L K | no | `snapshot("docker", match="Exited")` |
| `inspect` | linked records for a port or pid | read | L K | no | `inspect("port:5432")` |
| `report` | a section's report | read | L K | no | `report("Listening TCP ports")` |
| `layout` | the panes and their titles | read | L K | no | `layout()` |
| `brief` | core summary plus changes since this client's last brief | read | L K T N | no | `brief()` |
| `summary` | one summary section, or the list | read | L K T N | no | `summary("storage")` |
| `changes` | row changes from the store | read | L K T N | no | `changes(job="docker", since="2h")` |
| `events` | events from the store | read | L K T | no | `events("action.*", "30m")` |
| `read_pane` | the last lines of a pane, tile or section (also the Mind window's `mind`, `thoughts`, `bus`) | read | L K | no | `read_pane("network", 40)` |
| `lazy_feed` | Lazy's activity log | read | L K | no | `lazy_feed(20)` |
| `focus` | focus a pane | light | L K | no | `focus("Home")` |
| `zoom` | zoom a pane | light | L K | no | `zoom("B")` |
| `dashboard_key` | keys to the grid or the console (confirmations refused) | light | L K | no | `dashboard_key("Home", "F3")` |
| `dashboard_click` | a click in the grid or console (confirmations refused) | light | L K | no | `dashboard_click("Home", "Docker")` |
| `dashboard_confirm` | answer a ⚠ y/n confirmation | heavy | L K | **yes** | `dashboard_confirm("Home")` |
| `restart_pane` | restart the grid or console | light | L K | no | `restart_pane("console")` |
| `fix_layout` | re-fit the layout | light | L K | no | `fix_layout()` |
| `lazy_request` | hand Lazy a request | heavy | L K | **yes** | `lazy_request("find large files in ~/Downloads")` |
| `runbook` | read the operating book | read | L K | no | `runbook()` |
| `runbook_save` | save a recipe in the operating book | light | L K | no | `runbook_save(...)` |
| `propose` | write a ✎ draft for you | light | L K | no | `propose("setting", "lucytop.yaml:collector.floor_seconds", "600", "fewer wakeups")` |
| `drafts` | the open drafts | read | L K | no | `drafts()` |
| `current` | a draft target's effective text (masked) | read | L K | no | `current("prompt", "lazy_agent")` |
| `setting` | change one personal setting now | heavy | L K | **yes** | only when you say "apply it now" |
| `run_tests` | run the test suite | heavy | L K | **yes** | `run_tests()` |
| `decisions` | what waits on you | read | L K T | no | `decisions()` |
| `tasks` | task definitions and recent runs | read | L K | no | `tasks()` |
| `task_run` | queue a task run | light | L K | no | `task_run("optimize")` |
| `task_cancel` | cancel a task run | light | L K | no | `task_cancel("<run id>")` |
| `providers` | providers: availability, caps, billing, canary | read | L K | no | `providers()` |
| `preview` | what a profile's context recipe would send now | read | L K | no | `preview("lazy_answer")` |
| `chains` | approved shortcuts and their last runs | read | L K | no | `chains()` |
| `chain_run` | queue an approved shortcut | light | L K | no | `chain_run("storage_check", {"word": "FAIL"})` |
| `chain_propose` | propose a chain as a ★ shortcut Decision | light | L K | no | `chain_propose(text, "check storage daily")` |
| `plan_save` | save a plan document | light | L K | no | `plan_save("docker-cleanup", text)` |
| `plan_handoff` | hand Lucy a brief and a plan (information, not approval) | light | L K | no | `plan_handoff("prune images", "disk 91%", "docker-cleanup", 1)` |
| `plan_status` | plans and their step states | read | L K | no | `plan_status()` |
| `plan_result` | answer a handoff with a step's state | light | L K | no | `plan_result(...)` |
| `recall` | find what LucyTop knows | read | L K T | no | `recall("rotate logs", kinds="manual")` |
| `mind` | a voice's working set | read | L K | no | `mind("luke")` |
| `facts` | statements matching a pattern | read | L K | no | `facts("{rel: listens_on, obj: 5432}")` |
| `remember` | write a memory now | light | L K | no | `remember("staging DB is on 6543")` |
| `pin` | keep a memory from fading | light | L K | no | `pin("m:3f9a0c1d2e4b")` |
| `forget` | archive a memory (`erase=True`: file your erase as a Decision) | light | L K | no | `forget("m:3f9a0c1d2e4b")` |
| `note` | a line in the monologue or a task's focus | light | L K | no | `note("checked 5432", task="port")` |
| `dismiss_ask` | dismiss an open "remember this?" ask | heavy | L K | **yes** | `dismiss_ask(7)` |
| `models` | model servers, models, GPU and free memory | read | L K T | no | `models()` |
| `model_load` | load a model (a Decision if memory would run short) | light | L K | no | `model_load("ollama", "llama3.1:8b", {"num_ctx": 8192})` |
| `model_unload` | unload a model | light | L K | no | `model_unload("ollama", "llama3.1:8b")` |
| `model_pull` | pull a model: files a ⬇ Decision | heavy | L K | **yes** | `model_pull("ollama", "qwen3:32b")` |
| `model_remove` | remove a model: files a ⬇ Decision | heavy | L K | **yes** | `model_remove("ollama", "old:7b")` |
| `server_start` | start a server: a ▶ command for you in Lazy | heavy | L K | **yes** | `server_start("ollama")` |
| `server_stop` | stop a server: a ⬇ Decision or a ▶ command | heavy | L K | **yes** | `server_stop("ollama")` |
| `approve` | approve an action (not commands, memories or models) | heavy | L K | **yes** | `approve(41, "h:3f9a")` |
| `reject` | reject an action | heavy | L K | **yes** | `reject(41, "h:3f9a")` |
| `pause` | F12 pause on or off | heavy | L K | **yes** | `pause(true)` |
| `journal_slice` | journal entries in a window | read | T | — | a task's context |
| `task_result` | a task's last stored result | read | T | — | a task reads its own result |
| `read_file` | one file's text | heavy | T | Decision | only through `request_tool` |
| `init_step` | run an initialization recipe, indexer or baseline job | light | T | — | inside `init.*` recipes |
| `run_command` | a shell command a model wrote | command | T | never run by LucyTop | handed to you in Lazy |

(Argument values in the Example column are illustrative.)

#### The confirmation guard

- While a ⚠ question shows, the console marks it (`@lucy_confirm`), and `dashboard_key` and `dashboard_click` refuse
  `y`, Enter and clicks on both views. If that mark can't be read, they refuse anyway (fail closed); then they check
  the screen text too.
- A destructive key and `y` sent in one call are refused: "send it alone, read_pane, then use dashboard_confirm".
- `Q` (quit) is never sent, not even inside a typed word.
- `dashboard_key` accepts only plain characters, typed words and a fixed list of named keys (Up, Down, Left, Right,
  Enter, Escape, Tab, BTab, BSpace, Space, PageUp, PageDown, Home, End, C-v, F1–F12). Control characters, other
  control and meta keys, and raw escape sequences are refused, and so are the keys bound to edit (`e`), set (`=`) and
  window (`w`); at most 40 items, 60 characters each. More in [Keyboard, mouse and other apps](#14-keyboard-mouse-and-other-apps).
- Only `dashboard_confirm` answers a question, and it always asks you first.

```text
Lucy:  dashboard_key("console", ["a", "y"])
→      Error: 'a' asks a ⚠ question; send it alone, read_pane('console'), then use dashboard_confirm (the commander answers)
```

### Connecting Claude Code to LucyTop

Your other Claude Code sessions can read LucyTop's state.

```sh
lucytop --claude-access status
lucytop --claude-access on
lucytop --claude-access off
```

- `on` registers the user-scope MCP server **`lucytop-plane`** (profile `native`) through the `claude` CLI, and adds
  **one SessionStart hook** to `~/.claude/settings.json` that runs `lucytop.py --summary core --quiet`, so each new
  session starts with a short machine summary.
- `off` removes only those two entries; your other hooks and servers stay.
- Without the `claude` CLI: "Claude Code CLI not found; nothing changed".
- Also from F8 → 1, row Claude Code access, `o` (⚠).

**What other sessions can see**: `brief` (the summary core plus changes since their last brief), `summary` (any
section) and `changes` (row changes). Every call is journaled under source `claude-code`.

**What they can't**: no keys, clicks, panes, tasks, Lazy requests, drafts, Decisions, memories or recall.

If a session's LucyTop tools stop answering after an upgrade, type `/mcp` in that session and reconnect
`lucytop-plane` (in Lucy's or Luke's pane, reconnect `lucytop`), or restart the session.

```text
in another Claude Code session:
you:     brief me on this machine
Claude:  calls brief() → "MacBook Pro, macOS …; disk 71% used; Docker 4 up, 1 exited; since your last brief:
         web restarted at 13:12, a new listener on 8080."
```

### Connecting model servers and providers

**The registry** (`config/data/llm_providers.yaml`) lists the providers: `claude`, `codex`, `gemini`, `ollama`,
`lmstudio`, `llamacpp`, `vllm`. Each entry has a kind (cli or http), an address for HTTP ones, a billing kind and a
probe. To use a server on another port, change its `base` there (or add the port to `models.extra_ports` for
discovery).

**Discovery** of local model servers (`model_servers`, `model_list` collector jobs) probes:

1. the registry's loopback addresses (`127.0.0.1:11434`, `:1234`, `:8080`, `:8000`);
2. `models.extra_ports` on loopback;
3. the listening TCP sockets on this machine, read once with lsof (loopback included): a known port gains its
   process id, and a process named like `models.process_names` is probed on its own port.

Each probe is bounded (2 s each, 10 s in all). Nothing is assumed running.

**Auth limits**: LucyTop sends no credentials. A server answering 401/403 shows "needs auth — not supported". Codex
and Gemini CLIs keep their own sign-in; they show "plugin not installed" until their plugins ship.

**Billing safety**: see [AI and models](#billing-safety-never-silently-metered). In short: an API
key in the environment or an address off this machine makes a provider metered, unknown counts as metered, and no
fallback moves to a metered provider unless it says `allow_metered: true`.

### The Connections view (F3)

F3 zooms the Connections tile. It reads the collector's stored reading and re-checks live only before an action.

| Group | Shows |
|---|---|
| Wi-Fi, Wired, VPN, Tailscale | link state, network, addresses |
| Listening | ports open to the network, and the process behind each |
| Outbound, Telemetry | apps talking out, in counted steps |
| Microphone, Camera, Speaker | every device, `In use` or `Idle`, and which app uses it |
| Screen | remote screen sessions |
| Bluetooth, Input, Displays, Audio, USB, Thunderbolt | attached devices |

The mic/camera/speaker rows come from a small Swift helper (`LucySensors`) that reads CoreAudio and CoreMediaIO
"in use" flags. It opens no capture, so macOS shows no prompt. Without the Command Line Tools it isn't built, and
those rows are reduced.

Docker containers are on their own tile (Docker); full listening-port tables are in the Network tile's zoom and the
Inspector.

**Actions** (in a row's details): `t` stop process (SIGTERM), `k` force kill (SIGKILL), `w` Wi-Fi on/off, `v` VPN
connect/disconnect, `u` Tailscale up/down, `c` copy details. Each asks y/n first. Before acting, LucyTop re-reads the
live state; if it changed, you see "Changed since last reading — refreshed" and nothing is done.

```text
you press:  F3, ↓ to "Listening · 5432", Enter, k
you see:    ⚠ Force kill postgres (pid 812)?  Y yes · any other key cancels
you press:  y
next:       the process is killed; the row disappears on the next reading; the action is journaled
```

### The event bus and journal, for integrators

LucyTop's **event bus** is a Unix socket (`<data folder>/bus.sock`, private to your user) run by the collector. The
`events` table in the store is the record; the socket pushes new events live.

```sh
lucytop --bus status
lucytop --bus tail '*'
lucytop --bus tail 'action.*' 'pause.*'
```

Topics include `state.changed.*` (collector changes), `action.*` (Decisions), `pause.*`, `task.*`, `plan.handoff`,
`plan.result`, `episode.ended`, `settings.*`, `draft.*`, `journal.*`, `llm.call`, `logs.batch`, `dream.state`,
`dream.step`, `models.pull`, `knowledge.progress` and `store.evicted`. Patterns are shell-style (`*`).

**Subscribing read-only from an outside tool**: run `lucytop --bus tail <pattern>` and read its lines
(`#ID HH:MM:SS TOPIC SOURCE {payload}`). It falls back to polling the table if the socket isn't up, with no loss
within retention. Or read the timeline: `lucytop --journal --since 10m [--source S]`. Both are read-only. Payloads are
data, never instructions.

From an MCP client: Lucy's `events(topic, since)` (read, pre-allowed); `lucytop-plane` offers `brief`, `summary` and
`changes`.

### What never goes over MCP

- **Arbitrary commands.** No LucyTop tool runs a command you or a model typed. `lazy_request` only hands Lazy a
  request, and Lazy never runs anything without your Enter. `run_command` is never run by LucyTop.
- **Settings without asking.** `propose` only writes a draft; `setting` always asks.
- **Approvals of commands, memories and models.** Refused through Lucy.
- **Secrets.** Tool answers that carry text from your files, settings or the journal are masked; the knowledge tools'
  answers are fenced as "data, not instructions". Keychains, keys and the rest of the never-read list are never read
  at all.

See also [Safety and privacy](#9-safety-and-privacy).

## 14. Keyboard, mouse and other apps

This chapter covers three kinds of control:

1. **You**, with the keyboard and mouse, inside LucyTop.
2. **Lucy**, pressing keys and clicking inside LucyTop for you.
3. **Other apps** on your Mac: what LucyTop does with them, what it never does, and what Lucy can do through Claude
   Code.

**The limit in the beta:** LucyTop never sends keystrokes or clicks to other apps, never reads their windows or your
screen, and never asks macOS for **Accessibility**, **Input Monitoring**, **Screen Recording** or **Automation**.
Every key and click LucyTop sends goes to its own panes. Control of other apps is planned as a next step (see
[External control: planned](#external-control-planned)).

### Your keyboard and mouse in LucyTop

The keyboard is the main way in; see [Keys](#4-keys). The mouse works everywhere too:

| Do | Result |
|---|---|
| click a pane | focus it |
| click a tile or a row | select it |
| click it again within 400 ms (`ui.mouse.double_click_ms`) | zoom the tile, or open the row |
| click a section name in Lucy Control | open that section |
| click `⚖ n` on the status line | open Decisions |
| click the AI column's title | swap Lucy and Luke |
| wheel | scroll what's under the pointer |

```text
you do:     double-click the Docker tile
you see:    the Docker view fills the grid
you do:     click a container row, then press Esc
next:       back to the grid; the container stays selected, so Lazy can use it ("restart it")
```

### Lucy's keyboard and mouse: driving LucyTop for you

Lucy can operate LucyTop the way you would: read a pane, focus it, press keys, click. Ask in plain words:
"zoom the Docker tile and tell me what's exited", "open the Store row in Lucy Control", "scroll the logs up".

#### Her tools

| Tool | Does | Asks you? |
|---|---|---|
| `layout()` | lists the panes and their titles | no |
| `read_pane(key, lines)` | reads a pane's text: the grid, the console, Lazy, Logs, a Lucy Control pane, the Mind window's panes | no |
| `focus(key)` / `zoom(key)` | focus or zoom a pane | no |
| `dashboard_key(key, keys)` | presses keys in the grid (`Home`) or Lucy Control's console (`console`) | no |
| `dashboard_click(key, target, button, occurrence)` | clicks in the grid or the console | no |
| `dashboard_confirm(key)` | answers a ⚠ y/n question | **yes, always** |
| `restart_pane(key)` / `fix_layout()` | restarts the grid or console / re-fits the layout | no |

She presses keys and clicks in two places only: the **grid** on Home and the **console** in Lucy Control. She can
*read* Lazy and the other panes, but can't type into them. (To give Lazy a request she uses `lazy_request`, which
asks you.)

#### Keys she can press

`dashboard_key` takes up to 40 items. Each item is:

- a **named key**: Up, Down, Left, Right, Enter, Escape, Tab, BTab (Shift-Tab), BSpace, Space, PageUp, PageDown, Home,
  End, C-v, F1–F12;
- **one character**: any panel key (`4`, `/`, `a`, `p`…);
- a **word**, typed as is (for a search after `/`).

Always refused:

- `Q` (it would quit LucyTop), even inside a word;
- control and meta keys other than the named ones (they can edit or save);
- raw escape sequences (mouse reports, key codes, pastes);
- the keys bound to **edit** (`e`), **set** (`=`) and **window** (`w`): to change a setting she asks you with
  `setting` or drafts it with `propose`;
- `y` and Enter while a ⚠ question is on screen, or if she can't tell whether one is;
- a destructive key and `y` in one call.

#### Clicks she can make

`dashboard_click` clicks **visible text** (the first match, or the n-th with `occurrence`) or **`x,y`** pane
coordinates, with `left`, `middle`, `right`, `wheel_up` or `wheel_down`. Every click is refused while a ⚠ question
is on screen.

#### Example: "zoom the Docker tile and tell me what's exited"

```text
Lucy:  layout()                                  → Home: the grid, B: Lazy, C: Lucy …
Lucy:  dashboard_click("Home", "Docker")         → clicked "Docker"
Lucy:  dashboard_key("Home", "Enter")            → sent
Lucy:  read_pane("Home", 40)                     → … web   Exited (1) 12 minutes ago …
Lucy:  "web exited with code 1 twelve minutes ago; db is up. Want me to ask Lazy for the restart command?"
```

(Example output.)

#### Example: she can't approve on her own

```text
you:   approve decision 41
Lucy:  dashboard_key("console", ["0", "a", "y"])
→      Error: 'a' asks a ⚠ question; send it alone, read_pane('console'), then use dashboard_confirm (the commander answers)
Lucy:  dashboard_key("console", ["0", "a"])      → the ⚠ question shows
Lucy:  dashboard_confirm("console")              → Claude Code asks YOU to allow it
```

You see the question in the console and Claude Code's permission prompt. Nothing is decided until you allow it.

Every key and click Lucy sends is recorded in the journal (source `lucy-claude`).

### Other apps

#### What LucyTop does with other apps

| What | How |
|---|---|
| lists your apps and running apps | Storage · Apps tile and the apps indexer, read **without** Accessibility or automation |
| shows which app uses the camera, microphone or speakers | Connections (F3), from CoreAudio/CoreMediaIO "in use" flags; nothing is captured |
| stops or kills an app's process | Connections, `t` / `k`, after a y/n and a live re-check |
| Wi-Fi, VPN, Tailscale on/off | Connections, `w` / `v` / `u`, after a y/n |
| opens a document in a new terminal window | Lucy Control, `w`: in `ui.control.terminal`, else the terminal you're in |
| starts a local model server | never by itself: the start command waits in Lazy for your Enter |

#### What LucyTop never does (in the beta)

- type keys or click in another app;
- read another app's windows, or your screen;
- drive apps with AppleScript or Shortcuts on its own;
- ask for Accessibility, Input Monitoring, Screen Recording, Automation, Full Disk Access, Contacts, Calendar or
  Photos.

#### From Lazy

Lazy is your shell, so the usual macOS commands work, and Lazy can write them for you:

```text
you@host ~ % ?? open the shop site in Safari
Review ~ % open -a Safari https://shop.example.test
                                       ← Enter opens it
you@host ~ % ?? quit Slack
Review ~ % osascript -e 'tell application "Slack" to quit'
```

The first time a command uses `osascript` to control an app, macOS asks whether **your terminal app** may control it
(Automation). That's macOS asking about your terminal, not LucyTop.

#### Lucy through Claude Code's shell

Lucy *is* Claude Code, so besides LucyTop's tools she has Claude Code's own shell tool. **Claude Code asks your
permission for each call**, and each call is recorded in the journal. With your yes, she can use `open`, `osascript`
and other commands to work with apps that support them.

LucyTop's operating book gives her one such recipe: a Terminal window she can drive.

```text
you:   open a new terminal I can control from here
Lucy:  (Bash, asks you) osascript … tell application "Terminal" … do script "" … → window id 4120
you:   run "brew outdated" in it
Lucy:  (Bash, asks you) osascript -e 'tell application "Terminal" to do script "brew outdated" in window id 4120'
Lucy:  (Bash, asks you) osascript -e 'tell application "Terminal" to get contents of tab 1 of window id 4120'
Lucy:  "3 packages are outdated: …"
```

(Example output.) **Luke** has no shell tool, so he can't do this.

### External control: planned

Controlling other apps with keyboard and mouse input and accessibility controls is planned as one of the next
steps after this beta. It isn't on `feature/beta`, so this guide doesn't describe how it will work. The design
documents set the direction: it will be one more way to act, under the same rules as everything else (your approval
for anything consequential, macOS permission prompts asked openly, the target re-checked before each step). This
chapter will be updated when it ships.

## 15. Examples

End-to-end scenarios. Each has a goal, the steps, and the result. Screen text and output are **example output**:
illustrative, with placeholder names and values. The keys, commands, tools and settings are real.

---

### 1. "What's eating my CPU?"

**Goal:** find the process using the CPU and decide what to do.

1. Press **F2** (Home). The Compute tile shows:

   ```text
   ┌ Compute ─────────────────┐
   │ CPU          87%         │
   │ RAM est.     64%         │
   │ GPU          3%          │
   │ Top CPU      node 71% …  │
   │ Load 1/5/15  6.2 4.1 2.3 │
   └──────────────────────────┘
   ```

2. Select Compute and press **Enter** to zoom: the process tables, sorted by CPU. Press **p** to pin the zoom.
3. Press **?**. Lucy's input now reads `about the compute tile: `. Type `what is this node process and is it safe to
   stop?` and press Enter in Lucy's pane.
4. Lucy calls `inspect("pid:<pid>")` and answers: which app started it, its parent, its open ports.

**Result:** you know what it is. To stop it, use the Connections view or your shell; Lucy won't stop it on her own.

---

### 2. "Who's using my camera?"

1. Press **F3**.
2. Look at the **Camera** and **Microphone** groups:

   ```text
   ▾ CAMERA (1)
     Built-in Camera   In use   by com.example.meetings
   ▾ MICROPHONE (1)
     Built-in Mic      In use   by com.example.meetings
   ```

3. Press Enter on the row for details (process id, app bundle).

**Result:** you see the app by its bundle id. Nothing opened the camera to find out.

---

### 3. "Find and free port 5432"

1. In any shell:

   ```sh
   lucytop --inspect port:5432
   ```

   ```text
   port 5432  LISTEN  127.0.0.1
     pid 812  postgres  user <you>
   ```

2. Press **F3**, move to `Listening · 5432` (press `a` if it's hidden), press **Enter**.
3. Press **t** (stop, SIGTERM). If it won't stop, **k** (force kill).
4. The question: `⚠ Stop process postgres?` Press **y**.

**Result:** LucyTop re-reads the live state first. If the process changed since the reading, you get "Changed since
last reading — refreshed" and nothing happens. Otherwise it's stopped, and the action is in the journal.

---

### 4. "Write me a command to find big files" (Lazy)

1. Press **F5**. Type:

   ```text
   ~ ❯ ?? find the 20 biggest files under my home folder
   ```

2. Lazy writes a command into your prompt:

   ```text
   ~ ❯ find ~ -type f -size +100M -exec du -h {} + 2>/dev/null | sort -rh | head -20
   ```

3. Read it. Edit it if you want (it's just your prompt).
4. Press **Enter** to run it. Or clear the line to drop it.

**Result:** the command runs as your own shell command. The request, the model call and the command with its output
are one episode in the journal.

---

### 5. "Remember that the staging DB is on port 6543", then recall it

1. In Lazy:

   ```text
   ~ ❯ remember the staging DB is on port 6543
   ```

2. Days later, ask Lucy (F4): `which port is staging on?` She calls `recall("staging port")` and finds it:

   ```text
   [both] memory — the staging DB is on port 6543
   ```

3. Or from a shell:

   ```sh
   lucytop --recall "staging database port" --kinds memory
   ```

**Result:** the memory is found by meaning, even if you search with different words. It fades after weeks without
use; ask Lucy to `pin` it, or pin it yourself through her, to keep it.

---

### 6. Luke plans "clean up Docker images", Lucy carries it out

1. Press **F9** (Luke). Type: `plan a cleanup of Docker images I no longer use`.
2. Luke checks (`snapshot("docker")`, `recall`), then saves a plan with `plan_save("docker-cleanup", …)`:

   ```markdown
   # docker-cleanup
   - [ ] list dangling and unused images with their sizes
   - [ ] remove the dangling ones
   - [ ] report the space freed
   ```

3. You see it in **F8 → 8** (Plans). Luke hands step 1 to Lucy: `plan_handoff(...)`. Lucy's column title shows `●`.
4. When Lucy is idle, the handoff is typed into her pane. She lists the images and reports with `plan_result`; the
   step shows done in Plans.
5. For step 2 Lucy needs a shell command. She uses `lazy_request` (Claude Code asks you to allow it). Lazy drafts
   `docker image prune` into its prompt.
6. You read it in Lazy and press **Enter**.

**Result:** Luke planned, Lucy acted, and the one command that deletes something ran only on your Enter.

---

### 7. A shortcut: "if disk free is low, list the biggest folders"

1. Tell Lucy: `make a shortcut that warns me when free disk is low and shows the biggest folders`.
2. She writes a chain and files it with `chain_propose`:

   ```yaml
   name: low_disk
   purpose: warn when free disk is low and show what is big
   role: lucy
   inputs: {pattern: "Free  [0-9] GiB"}
   steps:
     - {tool: snapshot, args: {section: storage, match: Free}, as: free}
     - if: "${free} matches '${pattern}'"
       then:
         - {tool: snapshot, args: {section: storage, match: GiB}, as: big}
         - {stop: "low disk: ${big}"}
       else:
         - {stop: "disk ok: ${free}"}
   ```

   (Check what `snapshot("storage", match="Free")` prints on your machine and adjust the pattern.)

3. **F8 → 0**: a `★ shortcut low_disk` row. Enter shows the YAML in the leaf. Press **a**, then **y**.
4. Later: `run low_disk`. Lucy calls `chain_run("low_disk")`. It runs on the task runner with **no model call**;
   `chains()` shows the result.

**Result:** a check you can run any time, for free, that only reads.

---

### 8. Loading a local model, then pulling a new one

1. `lucytop --models list` shows Ollama with `llama3.1:8b` installed, not loaded.
2. Tell Lucy: `load llama3.1:8b`. That's a **light** action: `model_load` runs at once, because there's enough free
   memory.

   ```text
   loaded ollama · llama3.1:8b (5.6 GB); free after: 18.2 GB
   ```

3. Tell Lucy: `pull qwen3:32b`. That's **heavy**: Claude Code asks you to allow `model_pull`, and it files a
   Decision:

   ```text
   ● ⬇ model  pull qwen3:32b  spends
   ```

4. **F8 → 0**, select it, **a**, **y**. The task runner downloads it, re-checking the server first. F12 would stop it.

**Result:** loads are quick and free; downloads wait for your yes.

---

### 9. Reading the stream of thought and the mind graph

```sh
lucytop --thoughts --follow
```

```text
12-14 15:10:02 · lucy · now holding port:5432, postgres · mind.working_set
12-14 15:10:05 · lucy · postgres listens_on 5432 {conf: 0.9} · note
12-14 15:12:40 · luke · shares with lucy: docker:web because restarted twice · mind.share
12-14 15:31:00 · dreaming · coalesce: proposed 1 memory from 3 · dream
```

Ctrl-C ends it. Then:

```sh
lucytop --mind graph --voice lucy           # Mermaid; paste into any Mermaid viewer
lucytop --mind graph --voice lucy --text    # the same as statements
```

Or press **F10** for all of it live, side by side: the graph, the thoughts and every bus event.

**Result:** you see what each voice is holding and why, as it happens. Nothing here is a model's summary.

---

### 10. Pausing everything during a meeting

1. Press **F12**. The status line shows `⏸ PAUSED`.
2. Background tasks stop; a running summary call is cancelled; a model pull stops; Luke's handoffs are held; the
   librarian stops indexing and dreaming.
3. Lazy, Lucy and Luke still answer you, and the dashboard stays live.
4. After the meeting, press **F12** again. Queued runs start; held handoffs are delivered; approved actions run once.

---

### 11. Changing a setting, seeing the diff, restoring the previous version

1. **F8 → 7**, `/`, type `free_mb_min`, Enter.
2. Select `lucytop.yaml:models.free_mb_min`, press **=**, type `6144`, Enter. Saved as a new version.
3. Changed your mind? Press **u**, **y**: back to the previous value.

For a prompt:

1. **F8 → 5**, select `lazy_agent`, **e**. Edit in the leaf pane; it saves when the file settles.
2. **d** shows the diff from the repo text to yours.
3. **v** lists versions under the row. Select the older one, **u**, **y** to restore it.

---

### 12. Using `lucytop-plane` from another Claude Code session

1. Once: `lucytop --claude-access on`.
2. Open Claude Code in any project. The session starts with the machine summary (the SessionStart hook).
3. Ask: `brief me on this machine`. Claude calls `brief()`:

   ```text
   As of 15:40 · <host>
   macOS … · 48 GB · disk 71% used
   Docker: 4 up, 1 exited · listeners: 14
   Changes since your last brief: web restarted 13:12; new listener 8080 (node)
   ```

4. Ask for depth: `show the storage section` → `summary("storage")`.

**Result:** any Claude Code session knows your machine, read-only. It can't press keys, run tasks or decide anything.

---

### 13. First start: the init recipes and the consent Decision

1. Start LucyTop for the first time: `lucytop`.
2. The status line shows `⚖ 1`. **F8** opens on Decisions:

   ```text
   ● ⬇ model  Initialize: download MiniLM for search by meaning; macOS may ask for folders  spends
   ```

   Enter shows why: about 90 MB, over HTTPS, checked against a pinned hash; without it, recall is keyword-only.
3. Press **a**, **y**. MiniLM downloads. macOS may ask about Desktop, Documents and Downloads; answer as you like.
4. Watch progress: `lucytop --init`, or `lucytop --thoughts --follow`:

   ```text
   12-14 10:05:12 · librarian · init indexed 412 apps · …
   12-14 10:31:40 · librarian · init mapped 201334 files and folders · …
   ```

**Result:** the first baseline is built in the background, at low priority and mostly while you're idle.

---

### 14. A tool chain with `like`, `in`, `not` and a grammar operator

```yaml
name: db_listeners
purpose: report a database listener that is not on loopback
role: lucy
inputs: {port: "5432", name: postgres}
steps:
  - {tool: inspect, args: {query: "port:${port}"}, as: hit}
  - if: "${hit} like '%LISTEN%' and not ('127.0.0.1' in ${hit})"
    then:
      - if: "${name} kind_of 'database'"
        then: [{stop: "database ${name} listens on ${port} beyond loopback"}]
        else: [{stop: "${name} listens on ${port} beyond loopback"}]
    else:
      - {stop: "nothing exposed on ${port}"}
```

- `like '%LISTEN%'` matches any text containing LISTEN (case-insensitive).
- `'127.0.0.1' in ${hit}` is a substring test; `not` inverts it.
- `${name} kind_of 'database'` answers only from **facts** (the collector, an index, or you) that name `postgres`.
  If no fact says so, the condition is false. A heavy tool step placed under such a guard runs only when trusted
  statements back it.

Lucy proposes it with `chain_propose`; you approve the ★ row; `chain_run("db_listeners", {"port": "6543", "name": "postgres"})` runs it.

---

### More examples

Every chapter has smaller worked examples. See the capability index in the [README](README.md#capability-index).

## Glossary

Words as LucyTop uses them (from `docs/design/12_Nomenclature.md`).

**Action** — one record of something consequential, with a lifecycle: proposed → approved / rejected / expired →
running → done / failed. Decisions is its view.

**AI column** — the right-hand column of each window, showing one voice: Lucy (F4) or Luke (F9).

**Anticipation** — the mind's prediction of what a voice's next turn will need, kept ready.

**Automatic memory** — a small or highly unique memory kept without a Decision: soft, never pinned, never acts.
Undo in F8 → 6.

**Chain** — a short YAML program of LucyTop tool calls with `if`, `for_each`, `while`, `set` and `stop`. An approved
chain is a **shortcut** (★) and runs with no model call.

**Collector** — the one background process per machine that reads the machine and writes the store.

**Command** (▶) — a shell command proposed for you; it's typed into Lazy's prompt and runs only on your Enter.

**Console** — Lucy Control's main pane: the section list and the selected section's rows.

**Data folder** — where LucyTop keeps its data: `~/Library/Application Support/LucyTop/Lazy` on macOS.

**Decisions** — Lucy Control's section 0 (title "Command & Decisions"): everything waiting on you. `⚖ n` on the status
line.

**Draft** (✎) — a change Lucy or Luke proposed with `propose`; it applies only when you approve it.

**Dreaming** — memory upkeep in small steps while you and the machine are idle.

**Embedding space** — one way of turning text into vectors: `fast` (MiniLM, CPU, always on) or `long`
(nomic-embed-text through Ollama, off until you approve it).

**Episode** — a group of journal entries that belong together: one Lazy request, one Lucy turn.

**Event bus** — the live stream of events (`<data folder>/bus.sock`); `--bus tail`.

**Fact** — a statement that may act: status fact or confirmed, from the collector, an index of the machine, or you.

**Focus** — a voice's private monologue for one task.

**Gateway** — the one router every stateless and task model call goes through.

**Grammar of thought** — the compact form of a statement, `subject relation object {role: value}`. Plain English is
always valid too.

**Grid** — Home's main pane: the live tiles.

**Handoff** — Luke passing a plan step to Lucy; she answers with a result. Information, never approval.

**Hard / soft** — hard knowledge is true by its source and never fades; soft knowledge comes from experience and fades.

**Home** — the opening window (F2): the grid, Lazy under it, and the AI column.

**Hypothesis** — a statement that may not act: anything a voice, a model, a task or a document says.

**Indexer** — one part of the librarian that reads one kind of source (manuals, apps, settings, docs, file map, usage,
file summaries).

**Initialization recipes** — the chains that build the first baseline (`config/data/init/*.yaml`).

**Inspector** — the linked index of processes, apps, users, services, ports and paths (`/` on Home, `--inspect`).

**Journal** — the masked record of what happened, grouped in episodes.

**Lazy Terminal (Lazy)** — the AI shell (F5): a real zsh that also understands plain English. Also the `lazy` command.

**leaf** — the Markdown viewer and editor. In Lucy Control, the **leaf pane** under the console shows the selected
row's document live.

**Librarian** — the background process that keeps the library, answers recall, dreams and runs the mind.

**Library** — what the librarian knows: docs, chunks, vectors, the file map (`knowledge.sqlite3`).

**Light / heavy** — tool and action grades. Light runs freely; heavy always asks or becomes a Decision.

**Live view** — a generated Markdown document LucyTop rewrites as state changes (for example `views/thoughts.md`).

**Lucy** — the voice that acts (F4): execution and control.

**Lucy Control** — the second window (F8): the console, the leaf pane and the AI column.

**Mind window** — the third window (F10): the Mind, Thoughts and Bus panes, live, side by side.

**Luke** — the voice that advises (F9): management, advice and planning.

**Masking** — replacing secrets with `[redacted]`.

**MCP** — Model Context Protocol: how Lucy, Luke and other Claude Code sessions call LucyTop's tools.

**Memory** (✦ when proposed) — a short note in plain words, with accessibility, confidence and history. A record, not the truth.

**Mind / state of mind** — the graph of things, episodes and memories, with each voice's activation (`mind.sqlite3`).

**Model server** — a local server that hosts models: Ollama, LM Studio, llama.cpp, vLLM.

**Monologue** — the notes the voices write as they work; the shared one and each focus.

**Never-read list** — places the librarian never reads, in code. Settings can add to it, never remove.

**Norm** — what's normal for a job: a rolling baseline from the collector's data.

**Novelty gate** — skips a background model call when its input isn't new.

**Pane** — one tmux pane: the grid, the console, the leaf, or a terminal (Lucy, Luke, Lazy).

**Panel** — a titled box inside the older views a zoomed tile opens.

**Pause** — F12: stops background AI work until you press it again. `⏸ PAUSED`.

**Pin** — on Home, keep a zoomed tile; for memories, keep one from fading.

**Plan** — a Markdown document Luke writes, with checklist steps (F8 → 8).

**Profile** — a named choice of provider, model, fallbacks and limits for one use (for example `lazy_answer`).

**Provider** — a way to reach a model: claude, ollama, lmstudio, llamacpp, vllm (codex and gemini later).

**Recall** — finding what the library and memories hold, by meaning and keywords.

**Risk word** — `safe`, `spends` or `deletes`, on each Decision.

**Section** — one part of the console, by digit 0–8.

**Self-modification** — the librarian improving its own six memory and mind prompts after passed trials, with
automatic rollback; revert, restore and freeze are yours (`--selfmod`).

**Status line** — the bottom line: F-key tabs, host, `⚖ n`, tasks, voices, `⏸ PAUSED`.

**Store** — `state.sqlite3`: readings, history, events, the journal, actions.

**Stream of consciousness** — the readable timeline of thoughts (`--thoughts`). Never a model summary.

**Task** — one defined background model job (for example `log_summary`), run by the **task runner**.

**Tile** — one live part of the grid: Compute, Network, Logs, Docker, Connections, Storage · Apps.

**Voice** — Lucy or Luke.

**Window** — one rendering of the terminal: Home, Lucy Control or the Mind window.

**Working memory** — a voice's most active part of the mind, given to it every turn.

**Zoom** — Enter on a tile: it fills the grid. Esc returns.
