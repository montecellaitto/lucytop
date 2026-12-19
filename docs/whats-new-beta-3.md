# What's new in Beta 3

One short entry per milestone (`docs/design/56_Plan_Beta_3.md`).

## M6. Daemon, terminals and local servers (owner confirmed Dec 19)

Lazy and the curses overview work without tmux. The daemon keeps your shell running when its client closes. Reopen Lazy to reach the same shell, or use Ctrl-] to detach deliberately. Reconnect output is bounded; an older cursor reports a gap. A daemon restart still ends its shells.

`--doctor` explains missing pieces and the suggested hardware tier. Tier 0, with no local LLM, remains the default. `--models start SERVER` opts in to managed startup; only a server LucyTop can prove it started is stopped after its last lease has been idle. `--models install SERVER` and `--models pull SERVER MODEL` ask for Decisions. `--models load|unload SERVER MODEL` reuse the existing memory and pause checks. `--models switch PROFILE SERVER MODEL` waits for a Decision, comparable M0 evals and a real tool call before changing the profile.

`--decisions` shows items and their exact confirmation; `--decide ID approve EXPECT` uses that confirmation. Approved shell commands appear in Lazy for review and Enter. `--daemon stop` closes this HOME's daemon and shells. The loopback WebSocket is optional and disabled by default; the desktop itself is M7.

For the M6 owner test, start at the checkout root in a disposable terminal:

```sh
M6_ROOT="$PWD"
M6_HOME=$(mktemp -d /tmp/lucytop-m6-owner.XXXXXX)
mkdir "$M6_HOME/bin"
for M6_TOOL in python3 zsh sh bash env cat sleep touch git stty less; do
    M6_PROGRAM=$(command -v "$M6_TOOL") && ln -s "$M6_PROGRAM" "$M6_HOME/bin/$M6_TOOL"
done
export HOME="$M6_HOME" PATH="$M6_HOME/bin" TERM=xterm-256color
export LUCYTOP_SOCKET="lt-m6-owner-$$" LUCYTOP_COLLECTOR_LABEL=io.lucytop.collector.test
unset TMUX TMUX_PANE LUCY_PANE XDG_DATA_HOME XDG_CONFIG_HOME XDG_CACHE_HOME
python3 - <<'PY'
import json, os, socket
from contextlib import ExitStack
from lucytop.core import config
from lucytop.llm import gateway
with ExitStack() as sockets:
    bases = {}
    for entry in gateway.registry():
        if entry["kind"] == "http":
            sock = sockets.enter_context(socket.socket())
            sock.bind(("127.0.0.1", 0))
            bases[entry["id"]] = "http://127.0.0.1:"+str(sock.getsockname()[1])+("/v1" if entry["api"] == "openai" else "")
    config.private_folder(config.data_dir())
    with os.fdopen(os.open(config.overrides_path(), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
        json.dump({"lucytop.yaml":{"models":{"server_bases":bases}, "session":{"enabled":False},
                                  "knowledge":{"enabled":False}, "backup":{"enabled":False}}}, file)
print("Scratch model endpoints:", bases)
PY
printf 'export HOME=%q PATH=%q TERM=%q LUCYTOP_SOCKET=%q LUCYTOP_COLLECTOR_LABEL=%q\n' "$HOME" "$PATH" "$TERM" "$LUCYTOP_SOCKET" "$LUCYTOP_COLLECTOR_LABEL" > "$HOME/reconnect.zsh"
printf 'cd %q\n' "$M6_ROOT" >> "$HOME/reconnect.zsh"
printf 'In a new terminal, source %q\n' "$HOME/reconnect.zsh"
python3 lucytop.py --doctor
python3 lucytop.py --models tier
python3 lazy
```

In Lazy, run `M6_VALUE=kept; sleep 10; printf 'finished: %s\n' "$M6_VALUE"`. Close the terminal while it sleeps. In a new terminal source the printed reconnect file, run `python3 lazy`, and confirm the completion output and `echo "$M6_VALUE"`. Detach with Ctrl-], open `python3 lucytop.py --overview`, and press q. Lazy should still reconnect to the same shell. This PATH contains neither tmux nor a provider CLI.

The optional model portion uses the same scratch HOME. Choose an unused loopback port and set the owner-only `models.server_bases` override before linking an installed `ollama` into this scratch PATH. Check `--doctor` and `--models tier`, then `--models start ollama`. If installation is needed, request `--models install ollama`, review its Decision and the drafted command, and run it only after checking its installer and disk use. A Homebrew install changes that Homebrew installation; it is a separate explicit owner step. Request a chosen Qwen model with `--models pull ollama MODEL`, review the Decision and download estimate, then approve with its displayed title/hash. Check progress and digest, load and unload the same model, and confirm an adopted server is left running. No model is selected or downloaded by this test's setup.

After the optional model test, leave the daemon running until its idle dial expires and confirm its managed server stops. An adopted server must stay running. Finish with `python3 lucytop.py --daemon stop` from the scratch environment. Keep the scratch folder until its evidence is reviewed. Do not install/restart the live login service during this test.

## M0. Baseline and evaluation harness

LucyTop can now measure its own mind, so every later change is judged by numbers. Nothing in how the mind behaves has changed.

- `python3 lucytop.py --evals` runs everything and compares it with your baseline (exit 1 when a number got worse). It calls no model and runs on scratch copies, never on your live data.
- Four parts: the simulated day (doc 51's 16 moments), the simulated five-day machine run, your own recorded day, and your own questions.
- `--evals record` freezes a private copy of your stores to test against. `--evals status` shows what there is. `--evals run [PART ...]` runs only some parts.
- The first `--evals report` writes the baseline. Later ones never replace it; `--evals rebaseline` does.
- Your questions are in `<data folder>/evals/questions.yaml`. They, the recordings and the reports never go in the repo, and forgetting something erases it from them too.
- The numbers describe recall with nothing in its way. Live, a busy librarian can miss its deadline and fall back to keywords, and that isn't measured.

## M1. Tools folder and tool host

You can make a small program once, approve it, and then you, Lucy, Luke, background tasks and shortcuts can all run it.

- `python3 lucytop.py --tools new NAME` makes a folder to edit, `--tools approve NAME` shows you every file and asks, and `--tool NAME input=value` runs it.
- Any later change to a tool, even one character, stops it until you approve it again.
- Ask Lucy for a tool and she drafts it. It waits in Decisions (F8, 0); Enter shows its code, and nothing is saved or run until you approve.
- A tool that needs the screen, your keyboard and mouse, or the network asks you every time a voice wants to run it.
- Nothing checks that a tool declared everything it needs, so read the code before you approve it.
- Your tools are in `<data folder>/tools/`. What each run printed and made is in `<data folder>/artifacts/`.
- `memory-by-app` comes built in.
- Lucy Control now restarts itself after LucyTop's code changes, once you're not typing or answering anything. A failed approval shows in red.

## M1b. Storage foundation

What you and the voices say and do is now kept for good, and everything is backed up.

- Every message meant to last goes on a permanent log (`<data folder>/bus/`) and is on disk before LucyTop says it happened. A crash or a power cut loses none of them. `python3 lucytop.py --bus log` shows the last ones.
- Every night, while the Mac is idle, LucyTop backs up every store, the Stacks with their history, your tools, plans and settings: 7 daily, 4 weekly and 12 monthly copies in `<data folder>/backups/`. Once a week it restores one into a scratch folder to prove it works.
- `--backup now | status | drill | restore FOLDER`. Restoring never touches the live data folder. `--audit` fails when backups stop working.
- `--upgrade` now starts with a backup it has checked, and stops if it can't make one.
- Forgetting something also erases it from the log at once, and from the backups a minute or so later. A copy on another disk or in Time Machine is out of reach.
- Backups take room: about 1.5 GB each today, up to 35 GB in a year. Nearly all of it is the knowledge library, which can be rebuilt. Change how many are kept in F8 Settings (`/ backup`, then `=`): `backup.daily`, `weekly` and `monthly`, or set `backup.latest_only` to `[knowledge.sqlite3]` to keep only one copy of the library. Only you can change these, not Lucy or Luke. A backup that would leave less than 20 GB free is skipped, and you are told.
- One new package, `sqlite-vec`. Nothing else is installed without your yes.

## M2. Message contracts

Every message now says who sent it, to whom, what led to it and which conversation it belongs to.

- `python3 lucytop.py --bus tail` shows messages as they come, one readable line each. `--bus tail --conversation ID` shows one conversation so far and follows it.
- `--bus trail ID` shows what led to a message and everything it caused. Start from a line of yours.
- Tool calls, memory searches, what reaches each voice and each voice's answer are now on the permanent log, so it grows faster than before.
- Passwords and other sensitive text are held back. What Claude Code's own tools read or print is recorded by size only.
- Only you can decide, forget, pause or change Initiative: the bus refuses those messages from anyone else.
- `--bus status` counts messages whose cause nobody recorded. Panes still running older code add some until you restart them.
- The whole protocol, with examples: `docs/message-protocol.md`.

## M3, part A. Ideas and memory

Your memories are now ideas: one claim each, tied to what it is about, with where it came from.

- `python3 lucytop.py --ideas` lists them. `--ideas new "…" --about disk:backup` makes one, `--ideas revise ID "…"` rewords it and keeps the old words, and `--ideas show ID` shows everything about it.
- `--loops track ID --when "in 2 min"` keeps an idea open and brings it back to mind. The cue can also be a clock time, `tomorrow 9:00`, `stream:connections` (that reading moved) or `words:"backup disk"` (someone said them). `--loops done ID` closes it.
- When a loop comes back, the librarian says so under Thinking (F10), and Lucy and Luke hear it on their next turn. It doesn't start either of them.
- Something that isn't an idea is refused, and you're told why: more than one claim, a bare number like a pid, nothing it is about.
- All your memories came along with their ids, links and words. Old lists of running processes are now single lines that stay in the background.
- Readings can no longer push a memory or a journal line out: the journal has its own file, `journal.sqlite3`.
- `--audit` replays the log and checks that it makes the same ideas.

## M3, part B. A graph of thoughts

What Lucy and Luke have in mind is now ideas only. Processes, ports and apps have a file of their own.

- The Mind window (F10) and its graph (`m` in Attention) show ideas, with what each is about. `--ideas sample 10` picks ten at random.
- LucyTop forms ideas by itself, without a model: a surprise, a link that keeps coming back, something said that bears on something known. Each is a sentence you can read, marked as its own, unsure, and gone quiet after a few days if nothing uses it.
- Lucy and Luke hand in what they now think with a new tool, `ideas`, and are told why when one is refused.
- An idea nothing uses goes quiet. It isn't deleted: searching for it brings it back with its links, and says so when something newer speaks against it. Your own ideas, pinned ones and open loops never go quiet.
- Two ideas that say the same in the same words become one. Merging and splitting memories still asks you.
- The old automatic links ("pid 40957 links power and …") stay in the old file, unused. Their graph of things starts from what is still there.

## M4. Recall walks the idea graph

`python3 lucytop.py --recall "your question"` shows how LucyTop found each answer. Follow the links from the first match to a related idea, and look for the strength label before relying on it.

To continue from any hop, add `--via ID1 ID2` to your next question, ending with the idea you chose. Recall also looks for relevant words from the other voice in that conversation. To keep the path, use `python3 lucytop.py --ideas new "The permit belongs in the cobalt locker" --about job:shipping --via ID1 ID2` with your own claim, subject and IDs. Otherwise the path stays temporary.

New voice lines are searchable by keyword while the librarian is still embedding earlier work. An exact match can survive alongside another result from the same episode.

New ideas that share a subject and words can get a weak “similar” link. Its log entry points back to the new idea.

A focus change can bring related ideas to mind before a voice asks. LucyTop reuses a file it already checked if it hasn’t changed. The default search uses MiniLM and needs no Ollama installation.

## M5. Mike and the session host

Use `python3 lucytop.py --say "@luke @lucy compare the two options"` to give both voices a turn. The command prints an ask number. Use `--reply NUMBER` to read the updated answer and its sources. A correction such as `--kind plan --say "Compare two backup strategies"` is remembered for that line.

`--say "What is going on?"` lists pending Decisions, tasks, plans and open loops. The owner still decides in Decisions. F12 holds delivery while the queue continues to accept lines. Shell input goes to the terminal for the owner's Enter.

Read the shared pages with `--self show`, check the history with `--self log`, and use `--undo NUMBER` for a linked perception change while it is still the latest self revision. The self also supports named snapshots and restoration. See [session settings](../config/README.md#session-host-session-beta-3-m5).

### M5 owner walkthrough

Use an isolated test layout with its own data, socket and authorized subscription login. These examples use made-up information. Run from the test checkout in an owner shell outside a voice pane.

```sh
python3 lucytop.py --self add shared "We check our sources."
python3 lucytop.py --self tag good
python3 lucytop.py --say '$ pwd'
python3 lucytop.py --say '?? list the largest folders'
python3 lucytop.py --say 'Plan a comparison of two sample archives'
python3 lucytop.py --say 'Check the disk summary'
python3 lucytop.py --say 'Review the sample archives by Friday'
python3 lucytop.py --say '@luke @lucy compare cost and reliability'
python3 lucytop.py --say 'FYI the sample archive is offline today'
python3 lucytop.py --say 'Write a prompt for checking the sample inventory'
python3 lucytop.py --say 'Draft a prompt for summarizing a sample day'
python3 lucytop.py --say 'Open the system map'
python3 lucytop.py --say 'Which tasks ran?'
python3 lucytop.py --kind answer --say 'The second one'
python3 lucytop.py --say 'What if we kept both copies?'
python3 lucytop.py --say 'hmm'
python3 lucytop.py --say '@mike I prefer short summaries. What did you learn?'
python3 lucytop.py --say 'explain_self'
python3 lucytop.py --self gauges
python3 lucytop.py --self log
python3 lucytop.py --self show
```

For each line check its kind and destination. Use `python3 lucytop.py --reply 42` with the ask number printed for that line. The shell example waits for Enter. Check that each addressed voice contributes once and that the original wording survives. For an ambiguous answer, include the question number or loop ID.

Inspect the two prompt drafts in Decisions and approve each only if its contents and target are right. Press F12, send another line to Lucy, confirm it stays queued, then resume. During the day check that the queue and the voices agree. After checking the self change and its evidence, run `python3 lucytop.py --self restore good` and compare `--self show` with the tagged version.
