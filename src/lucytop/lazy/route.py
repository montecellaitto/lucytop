"""Decide locally whether a typed line is a shell command, a request, or a
request to write a command. Most lines are decided here instantly; only
genuinely ambiguous ones fall back to the Claude classifier.

Routes:
  run    the user's own line runs in zsh unchanged
  ask    Lazy answers or investigates (natural language)
  write  Lazy drafts a command into the buffer for review and editing
  unsure ask the Claude classifier (the previous behavior)
  memory `remember <text>` / `forget <id>` (then `forget <id> yes`: erased everywhere): the owner's own memory acts, kept locally (memory() below; no model);
         only a fresh request: within a conversation such a line is a reply to it

Explicit prefixes always win:
  ? text     ask
  ?? text    write a command
Alt-Enter in the Lazy shell runs the line literally without routing.
"""
import os
import re
import shlex
import subprocess as sp

import lucytop.core.config as lucy_config

WORDS = lucy_config.load("config/data/lazy_route.yaml")
PROSE = frozenset(WORDS["prose"].split())
QUESTION = frozenset(WORDS["question"].split())
CONTINUATION = re.compile("(?i)"+WORDS["continuation"])
WRITE = re.compile("(?i)"+WORDS["write"])
CAREFUL = frozenset(WORDS["careful"].split())

KNOWN_KINDS = frozenset(("alias", "function", "builtin", "command", "reserved", "hashed"))
MEMORY = re.compile(r"\s*(remember|forget)\s+(\S.*)", re.I | re.S)
MEMORY_ID = re.compile(r"m:[0-9a-f]{12}")
MATCHES = 5   # memories `forget <words>` lists


def syntax_ok(line):
    try:
        return sp.run(["/bin/zsh", "-fnc", line], stdin=sp.DEVNULL, stdout=sp.DEVNULL,
                      stderr=sp.DEVNULL, timeout=2).returncode == 0
    except (OSError, sp.SubprocessError):
        return False


def tokens(line):
    try:
        return shlex.split(line, comments=False, posix=True)
    except ValueError:
        return line.split()


def signal(word, cwd):
    """True when a single argument looks like shell syntax rather than English."""
    if not word:
        return False
    if word[0] in "-/~.$'\"" or word.startswith(("./", "../")):
        return True
    if any(ch in word for ch in "|&;<>(){}[]*?=$`@:\\/") and not word.endswith("?"):
        return True
    if re.fullmatch(r"[0-9][0-9.,:%kKmMgG]*", word) or re.match(r"(?i)[a-z][a-z0-9+.-]*://", word):
        return True
    if "." in word.strip(".") and not word.endswith("."):
        return True
    try:
        return os.path.lexists(os.path.join(cwd, word))
    except (OSError, ValueError):
        return False


def decide(line, kind="", cwd=".", conversation=False, check_syntax=True):
    """Return (route, reason). kind is zsh's `whence -w` kind for the first word."""
    text = line.strip()
    if not text:
        return "run", "empty line"
    if text.startswith("??"):
        return "write", "?? prefix"
    if text.startswith("?"):
        return "ask", "? prefix"
    found = MEMORY.fullmatch(text)
    if found and kind not in KNOWN_KINDS and not conversation:   # a real command of that name still runs; in a
        return "memory", f"{found.group(1).lower()}: kept locally"   # conversation the line is a reply first
    if conversation and CONTINUATION.match(text):
        return "ask", "reply to the conversation"
    words = tokens(text)
    first = words[0] if words else ""
    lower = [w.lower().strip(",.!?;:") for w in words]
    shell_like = any(ch in text for ch in "|&;<>$`") or bool(re.match(r"[A-Za-z_][A-Za-z0-9_]*=", text))
    args = words[1:]
    signals = sum(signal(w, cwd) for w in args)
    prose = sum(w in PROSE for w in lower[1:])
    question = text.endswith("?") or lower[0] in QUESTION
    if WRITE.search(text):
        return "write", "asks for a command"
    known = kind in KNOWN_KINDS or first.startswith(("./", "/", "~/")) or "=" in first
    if not known:
        if shell_like and check_syntax and syntax_ok(text):
            return "unsure", "shell syntax, unknown first word"
        return "ask", f"'{first}' is not a command" if first else "no command"
    if check_syntax and not syntax_ok(text):
        return "ask", "not valid zsh"
    if question and lower[0] in QUESTION and kind not in ("alias", "function"):
        return "ask", "reads as a question"
    if text.endswith("?") and prose >= 1 and not signals:
        return "ask", "question about something"
    if shell_like or (signals >= max(1, len(args) // 2) and not prose):
        return "run", "command syntax"
    if signals and prose:
        return "unsure", "mixes command syntax with English"
    if prose >= 2 or (prose and len(args) >= 3 and not signals):
        return "ask", "reads as a sentence"
    if not args:
        return "run", f"{kind} with no arguments"
    if os.path.basename(first) in CAREFUL and not signals:
        return "unsure", "destructive command with plain-word arguments"
    if prose:
        return "unsure", "mixes a command with English"
    return "run", f"{kind} with plain arguments"


def memory(line):
    """The owner's `remember <text>` (a memory written at once, source owner) or `forget <id>` (doc 51 ruling (a): the ⚠
    naming what it erases, then `forget <id> yes` erases it everywhere, knowledge/erase.py, door lazy; words instead of
    an id list the active memories that mention them). The message to show."""
    try:
        import lucytop.knowledge.memory as lucy_memory
    except ImportError as exc:   # never a crash in Lazy: memories are off, and why
        return f"Memories are off: {str(exc).splitlines()[0][:200] if str(exc) else type(exc).__name__}"
    import lucytop.plane.store as lucy_store
    found = MEMORY.fullmatch(line.strip())
    if not found:
        return "Usage: remember <text> | forget <id>"
    verb, rest = found.group(1).lower(), found.group(2).strip()
    if verb == "remember":
        try:
            mid = lucy_memory.remember(rest, source="owner", door="lazy")
        except ValueError as exc:
            return f"Not remembered: {exc}"
        return f"Remembered {mid}: {lucy_store.mask_text(rest)[0]}"
    words = rest.split()
    if words and MEMORY_ID.fullmatch(words[0]) and (len(words) == 1 or words[1:] == ["yes"]):
        import lucytop.knowledge.erase as lucy_erase   # doc 51 ruling (a): the owner's forget erases, after its ⚠
        try:
            if len(words) == 1:
                said = "\n".join("  "+x for x in lucy_erase.card_for([words[0]]))
                return f"⚠ Forget {words[0]} everywhere? It erases:\n{said}\nType: forget {words[0]} yes"
            got = lucy_erase.erase([words[0]], by="lazy")
        except ValueError:
            return f"No memory {words[0]}."
        except lucy_erase.Refused as exc:
            return f"Not forgotten: {exc}"
        return f"Forgot {words[0]}: erased everywhere ({len(got['memories'])} memor{'y' if len(got['memories']) == 1 else 'ies'}; tombstones only remain)."
    want = rest.casefold()
    with lucy_store.connect() as db:
        hits = [r for r in lucy_memory.listing(db, "active", lucy_config.number("memory.page", lucy_memory.PAGE)) if want in str(r["text"]).casefold()][:MATCHES]
    if not hits:
        return f"No memory mentions {lucy_store.mask_text(rest)[0]!r}."
    return "\n".join(["Which one? forget <id>:"]+[f"  {r['id']}  {' '.join(str(r['text']).split())[:120]}" for r in hits])


def explain(line, kind="", cwd=".", conversation=False):
    route, reason = decide(line, kind, cwd, conversation)
    return f"{route:6}  {reason}"
