"""Decide locally whether a typed line is a shell command, a request, or a
request to write a command. Most lines are decided here instantly; only
genuinely ambiguous ones fall back to the Claude classifier.

Routes:
  run    the user's own line runs in zsh unchanged
  ask    Lazy answers or investigates (natural language)
  write  Lazy drafts a command into the buffer for review and editing
  unsure ask the Claude classifier (the previous behavior)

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


def explain(line, kind="", cwd=".", conversation=False):
    route, reason = decide(line, kind, cwd, conversation)
    return f"{route:6}  {reason}"
