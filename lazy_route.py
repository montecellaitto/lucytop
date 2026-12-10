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

PROSE = frozenset("""
a an the my me i we you your our is are was were be been am it its it's this that these those
all every everything anything something any some each which what whats what's why how where when who
whose please can could should would will do does did don't doesnt doesn't isn't not
of for from with without about into onto to in on at by and or but if then than so just also
show tell list give get make help explain find out up down there here
""".split())

# Words that begin a question or request but are not commands themselves.
QUESTION = frozenset("how what why where when who whose can could should would is are does do did please explain tell show give help".split())

# A short reply to a pending conversation, never a command in that situation.
CONTINUATION = re.compile(
    r"(?i)^(yes|no|yep|nope|ok(ay)?|sure|thanks|thank you|why\??|do it|go ahead|that one|this one|"
    r"the (first|second|third|fourth|last|other) one|(first|second|third|last) one|both|neither|none|all of them|"
    r"again|try again|retry|same|same thing|more|continue|cancel|never ?mind)[.!?]*$")

WRITE = re.compile(
    r"(?i)\b(how (do|can|would|should) (i|we|you)|how to|what('?s| is) the command|command (to|for|that)|"
    r"write (me )?a command|give me (a |the )?command|one-?liner|syntax (for|to))\b")

# Lines whose arguments are destructive. Bare words here deserve a second opinion.
CAREFUL = frozenset("rm rmdir mv cp dd kill killall pkill chmod chown chflags shutdown reboot halt "
                    "launchctl diskutil defaults sudo truncate srm shred".split())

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
