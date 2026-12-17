"""Tool chains: a small declarative list of catalog tool steps with conditions and loops, run on the task runner through
tools.dispatch with no model call. An approved chain is a shortcut (★). A chain is plain data, never code: templates only
substitute ${var}, ${var.field} and ${item}; conditions are parsed by the hand-written parser below (never eval). The
grammar operators (design 32 §5: kind_of, part_of, has, possession, about, any/all/count, in, was/is) are answered by
knowledge/facts.py from statements that may act, on resolved terms only, never by a model.

Format (config/data/schemas/chains.yaml): name, purpose, role (lucy|luke|task), inputs (names with defaults), steps;
a step is exactly one of tool, if, for_each, while, set, stop. A step whose grade the role may not run directly (task:
read only; lucy/luke: read and light) becomes a Decision (an action, kind tool or command) and the run waits; it
resumes from that step once decided. Commands are never run here: an approved command went to the owner in Lazy.
Caps (chains.*): steps, nesting, loop iterations across all loops, wall seconds, condition depth; every loop is bounded.

Shortcuts: chain_propose creates a Decision of kind shortcut (payload: the parsed chain, masked); approving it stores
the chain as the document chain:<name> plus an active versions row (base hash: an edit approved meanwhile makes it
stale). chain_run queues an approved shortcut on the task runner.

Habits (doc 51 mechanism 12; owner 39 Q2): a shortcut the librarian proposes (knowledge/outcomes.py habits) for a kind
of surprise answered well by the same act again and again. Approved, it is queued by the mind loop when that surprise
recurs (habit_run: run chain:<name>, meta habit; never while F12 pauses) and runs with no voice. In such a run every
tool step must be exactly what the owner approved (step_hash: tool and args, a command's as its argv): any change is
refused and withdraws the habit (it needs re-approval). A step above the role's grades runs alone, a command step as its
exact argv (shell-free, bounded), unless it is irreversible (IRREVERSIBLE: delete, kill, send, spend, system settings):
then it asks the owner every time, as any chain step does; a command step runs alone only when its whole argv
has an undoable shape (undoable: Lazy's read-only CHECKS, UNDOABLE start/restart verbs), so interpreters, scripts and
everything else ask every time. A service_control step runs alone only as SERVICE_ALONE (DP, day 2 P2): a restart (the
fixed launchctl kickstart -k) of one of your own agents (gui/<uid>) the never-touch list allows and that the live
re-check finds running or loaded, through ui/services.py act(); a stop, a start, any system daemon or a failed
re-check asks (a Decision; a daemon's sudo line stays the owner's). A bad outcome withdraws it (withdraw: kept, never
deleted)."""
import difflib
import hashlib
import json
import re
import shlex
import subprocess
import sys
import threading
import time
from types import MappingProxyType
from typing import NamedTuple

import yaml

import lucytop.core.config as lucy_config
import lucytop.llm.tools as _tools
import lucytop.plane.actions as lucy_actions
import lucytop.plane.journal as lucy_journal
import lucytop.plane.pause as lucy_pause
import lucytop.plane.store as lucy_store
import lucytop.storage.message as lucy_message

ROLES = ("lucy", "luke", "task")
DIRECT = {"task": ("read",), "lucy": ("read", "light"), "luke": ("read", "light")}   # run inline; others: a Decision
NEVER = ("chain_run", "chain_propose", "approve", "reject", "pause")   # a chain never runs or proposes a chain, decides or pauses
SCHEMA = "config/data/schemas/chains.yaml"
NAME = re.compile(r"[a-z][a-z0-9_]{0,47}")
VAR = re.compile(r"[A-Za-z][A-Za-z0-9_]*")
SOURCE = re.compile(r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)*")
REF = re.compile(r"\$\{([A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)*)\}")
TYPES = ("empty", "null", "number", "text", "list", "true", "false")
WORD_OPS = ("like", "similar", "contains", "matches", "in")
# Design 32 §5, answered by knowledge/facts.py from statements that may act (never a model): kind_of, part_of, has,
# about (comparisons), possession (${x}'s attr), any/all/count (quantifiers), in (context) and was/is (tense).
GRAMMAR = ("kind_of", "has", "part_of", "possession", "about", "any", "all", "count", "was", "is", "in")
GRAMMAR_OPS = ("kind_of", "part_of", "has", "about")
QUANTIFIERS = ("any", "all")
POSS = re.compile(r"'s\s+([A-Za-z_][A-Za-z0-9_]*)")
MAX_TERMS = 20      # default of chains.max_terms
MAX_PATTERN = 200   # default of chains.max_pattern
STATUSES = ("done", "stopped", "waiting", "rejected", "failed", "paused", "cancelled")
HANDED = "handed to the owner (commands are never run by LucyTop)"
# Doc 51 mechanism 12 (owner 39 Q2, Law 1): a habit step that names one of these (its tool, or a word of its args or
# argv) can't be undone and asks the owner every time; pinned in tests/structure/security.json. Errs toward asking.
IRREVERSIBLE = MappingProxyType({
    "delete": ("rm", "rmdir", "unlink", "srm", "shred", "truncate", "trash", "delete", "remove", "erase", "purge",
               "uninstall", "model_remove"),
    "kill": ("kill", "killall", "pkill", "stop", "halt", "shutdown", "reboot", "bootout", "terminate", "server_stop"),
    "send": ("send", "mail", "sendmail", "mailx", "curl", "wget", "scp", "sftp", "ssh", "rsync", "nc", "osascript",
             "upload", "post", "publish", "push"),
    "spend": ("spend", "buy", "purchase", "pay", "install", "pull", "model_pull", "softwareupdate", "mas"),
    "system settings": ("sudo", "defaults", "systemsetup", "networksetup", "pmset", "scutil", "nvram", "csrutil", "spctl",
                        "dscl", "tccutil", "fdesetup", "profiles", "chmod", "chown", "setting"),
})
# Doc 51 mechanism 12 (design partner, Dec 14): the only command shapes an approved habit runs without asking, besides
# Lazy's read-only CHECKS (lazy/terminal.py, reused): start and restart verbs, each with exactly one non-option
# argument (ARG). Every other command, interpreters and script files included, asks every time. Pinned in
# tests/structure/security.json; argv[0] is compared by its base name.
ARG = "<arg>"
UNDOABLE = (("launchctl", "kickstart", ARG), ("launchctl", "kickstart", "-k", ARG),
            ("brew", "services", "start", ARG), ("brew", "services", "restart", ARG),
            ("docker", "start", ARG), ("docker", "restart", ARG),
            ("open", "-a", ARG), ("open", "-b", ARG))
SERVICE_ALONE = {"action": "restart", "domain": "gui"}   # the only service_control a habit runs without asking
HABIT_CHANGED = "changed since the owner approved the habit: refused, it needs re-approval"
NUMBER = re.compile(r"\s*-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?\s*")


def _get(key):
    return lucy_config.get(f"chains.{key}")


def _clock():
    return time.monotonic()


class Chain(NamedTuple):
    name: str
    purpose: str
    role: str
    inputs: dict
    steps: list
    keys: tuple = ()


class ChainResult(NamedTuple):
    status: str
    vars: dict
    log: list
    pending_action: int | None = None
    resume: dict | None = None


def load(text) -> Chain:
    """A chain from its YAML (or JSON) text; ValueError when it is not a mapping. validate() reports the rest."""
    if not isinstance(text, str):
        raise ValueError("a chain is YAML text")
    if len(text.encode()) > int(_get("max_text_bytes")):
        raise ValueError(f"longer than chains.max_text_bytes ({_get('max_text_bytes')})")
    try:
        d = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ValueError(f"not YAML: {str(exc).splitlines()[0]}") from None
    return from_dict(d)


def from_dict(d) -> Chain:
    if not isinstance(d, dict):
        raise ValueError("a chain is a mapping: name, purpose, role, inputs, steps")
    return Chain(str(d.get("name") or ""), str(d.get("purpose") or ""), str(d.get("role") or ""),
                 d.get("inputs") if d.get("inputs") is not None else {}, d.get("steps"), tuple(str(k) for k in d))


def as_dict(chain) -> dict:
    return {"name": chain.name, "purpose": chain.purpose, "role": chain.role, "inputs": chain.inputs, "steps": chain.steps}


def _schema():
    return lucy_config.base(SCHEMA)


# Conditions ---------------------------------------------------------------------------------------------------------

TOKEN = re.compile(r"""\s*(?:(?P<ref>\$\{[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)*\})
  |(?P<str>'(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*")
  |(?P<num>-?\d+(?:\.\d+)?(?![\w.]))
  |(?P<op>==|!=|<=|>=|<|>)
  |(?P<paren>[()])
  |(?P<word>[A-Za-z_][A-Za-z0-9_-]*))""", re.X)


def _tokens(text):
    out, i, text = [], 0, str(text)
    while i < len(text):
        if not text[i:].strip():
            break
        p = POSS.match(text, i) if out and out[-1][0] == "ref" else None
        if p is not None:   # ${x}'s attr: possession, right after the reference
            out.append(("poss", p.group(1)))
            i = p.end()
            continue
        m = TOKEN.match(text, i)
        if m is None:
            raise ValueError(f"unexpected {text[i:].lstrip()[:12]!r}")
        kind = m.lastgroup
        value = m.group(kind)
        i = m.end()
        if kind == "str":
            value = re.sub(r"\\(.)", r"\1", value[1:-1], flags=re.S)
        elif kind == "ref":
            value = value[2:-1]
        out.append((kind, value))
    return out


class _Parser:
    def __init__(self, text):
        self.toks, self.i, self.terms, self.depth, self.nots, self.inside = _tokens(text), 0, 0, 0, 0, 0
        self.most = int(_get("max_cond_depth"))

    def peek(self, kind=None, value=None):
        t = self.toks[self.i] if self.i < len(self.toks) else None
        if t is None or (kind and t[0] != kind) or (value and t[1] != value):
            return None
        return t

    def take(self, what="more"):
        if self.i >= len(self.toks):
            raise ValueError(f"expected {what} at the end")
        self.i += 1
        return self.toks[self.i-1]

    def parse(self):
        if not self.toks:
            raise ValueError("empty condition")
        e = self.any_of()
        if self.i < len(self.toks):
            raise ValueError(f"unexpected {self.toks[self.i][1]!r}")
        return e

    def any_of(self):
        parts = [self.all_of()]
        while self.peek("word", "or"):
            self.take()
            parts.append(self.all_of())
        return parts[0] if len(parts) == 1 else ("or", parts)

    def all_of(self):
        parts = [self.unary()]
        while self.peek("word", "and"):
            self.take()
            parts.append(self.unary())
        return parts[0] if len(parts) == 1 else ("and", parts)

    def unary(self):
        if self.peek("word", "not"):
            self.take()
            self.nots += 1
            if self.nots > self.most:
                raise ValueError(f"not nests too deep (chains.max_cond_depth is {self.most})")
            e = ("not", self.unary())
            self.nots -= 1
            return e
        if self.peek("paren", "("):
            self.take()
            self.depth += 1
            if self.depth > self.most:
                raise ValueError(f"groups nest too deep (chains.max_cond_depth is {self.most})")
            e = self.any_of()
            if not self.peek("paren", ")"):
                raise ValueError("unbalanced parentheses")
            self.take()
            self.depth -= 1
            return e
        if self.peek("word") and self.toks[self.i][1] in QUANTIFIERS and self._call():
            name = self.take()[1]
            self.term()
            ref, cond = self.quantified()
            return ("quant", name, ref, cond)
        return self.compare()

    def _call(self):
        nxt = self.toks[self.i+1] if self.i+1 < len(self.toks) else None
        return nxt == ("paren", "(")

    def quantified(self):
        """( ${list} [where <condition on it>] ): the list and the condition (None: the items themselves)."""
        self.take()
        kind, value = self.take("a list")
        if kind != "ref":
            raise ValueError(f"a quantifier takes a ${{list}}, got {value!r}")
        cond = None
        if self.peek("word", "where"):
            self.take()
            self.inside += 1
            self.depth += 1
            if self.depth > self.most:
                raise ValueError(f"groups nest too deep (chains.max_cond_depth is {self.most})")
            cond = self.any_of()
            self.depth -= 1
            self.inside -= 1
        if not self.peek("paren", ")"):
            raise ValueError("a quantifier ends with )")
        self.take()
        return value, cond

    def operand(self):
        kind, value = self.take("a value")
        if kind == "ref":
            if self.peek("poss"):
                return ("poss", value, self.take()[1])
            return ("ref", value)
        if kind in ("str", "num"):
            return ("lit", value)
        if kind == "word" and value == "it":
            if not self.inside:
                raise ValueError("it is only used inside any(...), all(...) or count(...) after where")
            return ("it",)
        if kind == "word" and value == "count" and self.peek("paren", "("):
            return ("count", *self.quantified())
        raise ValueError(f"expected a value, got {value!r}")

    def term(self):
        self.terms += 1
        most = lucy_config.number("chains.max_terms", MAX_TERMS)
        if self.terms > most:
            raise ValueError(f"more than {most} terms")

    def compare(self):
        left = self.operand()
        kind, value = self.take("an operator")
        if kind == "op":
            op = value
        elif kind == "word" and value in WORD_OPS:
            op = value
        elif kind == "word" and value in GRAMMAR_OPS:
            right = self.operand()
            self.term()
            where, tense = None, None
            while value != "about" and self.peek("word") and self.toks[self.i][1] in ("in", "was", "is"):
                word = self.take()[1]
                if word == "in" and where is None:
                    where = self.operand()
                elif word != "in" and tense is None:
                    tense = word
                else:
                    raise ValueError(f"{word} given twice")
            return ("gram", value, left, right, where, tense)
        elif kind == "word" and value == "not" and self.peek("word", "in"):
            self.take()
            op = "not in"
        elif kind == "word" and value == "is":
            neg = bool(self.peek("word", "not")) and bool(self.take())
            _, typ = self.take("a type")
            if typ not in TYPES:
                raise ValueError(f"is: unknown type {typ!r} (one of {', '.join(TYPES)})")
            self.term()
            return ("is", neg, left, typ)
        else:
            raise ValueError(f"unknown operator {value!r}")
        right = self.operand()
        if op == "matches" and right[0] == "lit":
            _pattern(right[1])
        if op == "like" and right[0] == "lit":
            _like_parts(right[1])
        self.term()
        return ("cmp", op, left, right)


def _pattern(p):
    if len(p) > lucy_config.number("chains.max_pattern", MAX_PATTERN):
        raise ValueError(f"matches: pattern longer than {lucy_config.number('chains.max_pattern', MAX_PATTERN)} characters")
    try:
        re.compile(p)
    except re.error as exc:
        raise ValueError(f"matches: bad pattern: {exc}") from None
    return p


def parse_cond(text):
    """The condition's tree; ValueError with the reason (never evaluates anything)."""
    return _Parser(text).parse()


def _refs(node):
    if node is None:
        return []
    if node[0] in ("or", "and"):
        return [r for n in node[1] for r in _refs(n)]
    if node[0] == "not":
        return _refs(node[1])
    if node[0] == "is":
        return _refs(node[2])
    if node[0] == "cmp":
        return _refs(node[2])+_refs(node[3])
    if node[0] == "gram":
        return _refs(node[2])+_refs(node[3])+_refs(node[4])
    if node[0] == "quant":
        return [node[2]]+_refs(node[3])
    if node[0] == "count":
        return [node[1]]+_refs(node[2])
    return [node[1]] if node[0] in ("ref", "poss") else []


def _sole_about(node):
    """True when `about` alone can make the condition hold (design 32 §5: never the sole guard on a heavy step)."""
    kind = node[0]
    if kind == "gram":
        return node[1] == "about"
    if kind == "or":
        return any(_sole_about(n) for n in node[1])
    if kind == "and":
        return all(_sole_about(n) for n in node[1])
    if kind == "not":
        return _sole_about(node[1])
    if kind == "quant":
        return node[3] is not None and _sole_about(node[3])
    return False


def _json(v):
    if isinstance(v, str) and v.strip()[:1] in ("[", "{"):
        try:
            return json.loads(v)
        except ValueError:
            return v
    return v


def _num(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str) and NUMBER.fullmatch(v):
        return float(v)
    return None


def _text(v):
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (list, dict)):
        return json.dumps(v, ensure_ascii=False)
    return str(v)


def _eq(a, b):
    na, nb = _num(a), _num(b)
    return na == nb if na is not None and nb is not None else _text(a) == _text(b)


def _in(item, box):
    box = _json(box)
    if isinstance(box, list):
        return any(_eq(item, x) for x in box)
    if isinstance(box, dict):
        return _text(item) in box
    return _text(item) in _text(box)


def _like_parts(pattern):
    """A LIKE pattern as its %-separated segments: (regex of literals and '.' from _, width). No quantifier, so no
    backtracking. Longer than chains.max_pattern characters is refused."""
    if len(pattern) > lucy_config.number("chains.max_pattern", MAX_PATTERN):
        raise ValueError(f"like: pattern longer than {lucy_config.number('chains.max_pattern', MAX_PATTERN)} characters")
    return [(re.compile("".join("." if c == "_" else re.escape(c) for c in seg), re.S), len(seg))
            for seg in pattern.lower().split("%")]


def _like(text, pattern):
    """SQL LIKE, case-insensitive: % any run, _ one character. The first segment is anchored at the start, the last
    at the end, each middle one taken at its leftmost match: one regex search per segment over the text."""
    t, parts = text.lower(), _like_parts(pattern)
    if len(parts) == 1:
        return parts[0][0].fullmatch(t) is not None
    (first, wfirst), (last, wlast) = parts[0], parts[-1]
    pos, end = wfirst, len(t)-wlast
    if end < pos or not first.match(t) or not last.fullmatch(t, end):
        return False
    for seg, width in parts[1:-1]:
        if width:
            m = seg.search(t, pos, end)
            if m is None:
                return False
            pos = m.end()
    return True


SIMILAR_CHARS = 2000   # default of chains.similar_chars: similar compares at most this many characters of each side (difflib is quadratic)


def _norm(v):
    return " ".join(_text(v).lower().split())[:lucy_config.number("chains.similar_chars", SIMILAR_CHARS)]


MATCHER = "import json,re,sys;p,t=json.load(sys.stdin);sys.stdout.write('1' if re.search(p,t) else '0')"


def _matches(pattern, text):
    """re.search in a child interpreter, killed after chains.match_seconds: a pathological pattern never hangs a run."""
    _pattern(pattern)
    limit = float(_get("match_seconds"))
    try:
        got = subprocess.run([sys.executable, "-I", "-c", MATCHER], input=json.dumps([pattern, text]), text=True,
                             capture_output=True, timeout=limit)
    except subprocess.TimeoutExpired:
        raise ValueError(f"matches: took longer than {limit:g}s") from None
    if got.returncode != 0 or got.stdout not in ("0", "1"):
        raise ValueError("matches: the pattern could not run")
    return got.stdout == "1"


def _is(v, typ):
    j = _json(v)
    if typ == "empty":
        return v is None or (isinstance(j, str) and not j.strip()) or (isinstance(j, (list, dict)) and not j)
    if typ == "null":
        return v is None
    if typ == "number":
        return _num(v) is not None
    if typ == "text":
        return isinstance(v, str) and _num(v) is None and not isinstance(j, (list, dict))
    if typ == "list":
        return isinstance(j, list)
    want = typ == "true"
    return v is want or (isinstance(v, str) and v.strip().lower() == typ)


class _Env:
    """What a condition is evaluated against: the variables, the per-term check, the facts (opened on first use) and
    the current item of a quantifier (`it`)."""
    def __init__(self, vars, check=None, facts=None):
        self.vars, self.check, self._facts, self.own, self.it = vars, check, facts, None, []

    def facts(self):
        if self._facts is None:
            import lucytop.knowledge.facts as lucy_facts
            self._facts = self.own = lucy_facts.Facts()
        return self._facts() if callable(self._facts) else self._facts

    def close(self):
        if self.own is not None:
            self.own.close()


def _items(v):
    """A quantifier's items: a JSON list, or the non-blank lines of a text; at most chains.max_iterations."""
    j = _json(v)
    items = j if isinstance(j, list) else [line for line in v.splitlines() if line.strip()] if isinstance(v, str) else \
        [] if v is None else [v]
    most = int(_get("max_iterations"))
    if len(items) > most:
        raise ValueError(f"a quantifier over {len(items)} items: more than max_iterations ({most})")
    return items


def _truthy(v):
    return not _is(v, "empty") and not _is(v, "false") and _num(v) != 0


def _matching(node, env):
    """Per item of a quantifier (or count): whether it satisfies the condition (with none: whether it is truthy)."""
    _, ref, cond = node[-3:] if node[0] == "quant" else node
    out = []
    for item in _items(resolve(ref, env.vars)):
        env.it.append(item)
        try:
            ok = _eval(cond, env) if cond is not None else _truthy(item)
        finally:
            env.it.pop()
        out.append(ok)
    return out


def _value(node, env):
    kind = node[0]
    if kind == "ref":
        return resolve(node[1], env.vars)
    if kind == "it":
        return env.it[-1]
    if kind == "poss":
        return env.facts().possession(_text(resolve(node[1], env.vars)), node[2])
    if kind == "count":
        return sum(_matching(node, env))
    return node[1]


def _eval(node, env):
    kind = node[0]
    if kind == "or":
        return any(_eval(n, env) for n in node[1])
    if kind == "and":
        return all(_eval(n, env) for n in node[1])
    if kind == "not":
        return not _eval(node[1], env)
    if env.check is not None:   # per term: the run's deadline and stop flag hold inside one condition too
        env.check()
    if kind == "is":
        return _is(_value(node[2], env), node[3]) != node[1]
    if kind == "quant":
        seen = _matching(node, env)
        return any(seen) if node[1] == "any" else all(seen)
    if kind == "gram":
        op, x, y = node[1], _text(_value(node[2], env)), _text(_value(node[3], env))
        if op == "about":
            return bool(env.facts().about(x, y))
        where = None if node[4] is None else _text(_value(node[4], env))
        return bool(getattr(env.facts(), op)(x, y, in_=where, tense=node[5] or "is"))
    op, a, b = node[1], _value(node[2], env), _value(node[3], env)
    if op in ("==", "!=", "<", "<=", ">", ">="):
        na, nb = _num(a), _num(b)
        x, y = (na, nb) if na is not None and nb is not None else (_text(a), _text(b))
        return {"==": x == y, "!=": x != y, "<": x < y, "<=": x <= y, ">": x > y, ">=": x >= y}[op]
    if op == "like":
        return _like(_text(a), _text(b))
    if op == "similar":
        return difflib.SequenceMatcher(None, _norm(a), _norm(b)).ratio() >= float(_get("similar_threshold"))
    if op == "contains":
        return _in(b, a)
    if op == "in":
        return _in(a, b)
    if op == "not in":
        return not _in(a, b)
    return _matches(_text(b), _text(a))


def _grammar(node):
    """The grammar operators a condition uses ({"kind_of", "about", "possession", ...}); empty for a plain one."""
    if node is None or not isinstance(node, tuple):
        return set()
    kind = node[0]
    if kind == "gram":
        return {node[1]} | _grammar(node[2]) | _grammar(node[3]) | _grammar(node[4])
    if kind == "poss":
        return {"possession"}
    if kind in ("or", "and"):
        return set().union(*(_grammar(n) for n in node[1]))
    if kind == "not":
        return _grammar(node[1])
    if kind == "is":
        return _grammar(node[2])
    if kind == "cmp":
        return _grammar(node[2]) | _grammar(node[3])
    if kind == "quant":
        return {node[1]} | _grammar(node[3])
    if kind == "count":
        return {"count"} | _grammar(node[2])
    return set()


def act(step, guards, about=False) -> bool:
    """Design 33 §F act(step, Γ), the gate for a chain step under a grammar guard: it may run only when Γ, the
    statements that made its guards hold, is non-empty and every one may act (grammar.may_act: a fact or confirmed
    statement from the collector, an index of machine state or the owner; never a voice, a model, a task or a
    document), so I2 holds by construction. `about` (recall: no statements) may guard alone only a step below heavy:
    with about and an empty Γ, a heavy or command step is refused. step: a chain step ({"tool": name}) or a tool name."""
    import lucytop.knowledge.grammar as lucy_grammar
    guards = list(guards or ())
    if not all(isinstance(g, lucy_grammar.Statement) and lucy_grammar.may_act(g) for g in guards):
        return False
    if guards:
        return True
    name = step.get("tool") if isinstance(step, dict) else step
    grade = getattr(_tools.CATALOG.get(name), "grade", None)
    return bool(about) and grade is not None and grade not in ("heavy", "command")


def evaluate(expr, vars, check=None, facts=None) -> bool:
    """True or False for a condition over vars; ValueError for a bad condition or an unknown variable. check() runs
    before each term (a running chain's deadline and stop flag). facts: what answers the grammar operators (a
    knowledge.facts.Facts, or a callable giving one; default one opened on first use and closed after)."""
    env = _Env(vars, check, facts)
    try:
        return bool(_eval(parse_cond(expr), env))
    finally:
        env.close()


# Templates ----------------------------------------------------------------------------------------------------------

def resolve(path, vars):
    """${var}, ${var.field}, ${var.0}: a field of a JSON text result is read from its parsed JSON; a missing field is
    None. An unknown variable is a ValueError."""
    parts = path.split(".")
    if parts[0] not in vars:
        raise ValueError(f"unknown variable ${{{parts[0]}}}")
    v = vars[parts[0]]
    for p in parts[1:]:
        v = _json(v)
        if isinstance(v, dict):
            v = v.get(p)
        elif isinstance(v, list) and p.isdigit() and int(p) < len(v):
            v = v[int(p)]
        else:
            v = None
    return v


def render(value, vars):
    """Substitute ${...} references only (a value that is exactly one reference keeps its type); nothing else in the
    text means anything: backticks, $(...) and ${__x__} stay literal."""
    if isinstance(value, str):
        m = REF.fullmatch(value)
        if m:
            return resolve(m.group(1), vars)
        return REF.sub(lambda m: _text(resolve(m.group(1), vars)), value)
    if isinstance(value, list):
        return [render(v, vars) for v in value]
    if isinstance(value, dict):
        return {k: render(v, vars) for k, v in value.items()}
    return value


def _template_refs(value):
    if isinstance(value, str):
        return REF.findall(value)
    if isinstance(value, list):
        return [r for v in value for r in _template_refs(v)]
    if isinstance(value, dict):
        return [r for v in value.values() for r in _template_refs(v)]
    return []


# Validation ---------------------------------------------------------------------------------------------------------

def _kind(step, schema):
    if not isinstance(step, dict):
        return None, "a step is a mapping"
    kinds = [k for k in schema if k in step]
    if len(kinds) != 1:
        return None, f"a step is exactly one of {', '.join(schema)}"
    spec = schema[kinds[0]]
    extra = set(step)-set(spec.get("required", []))-set(spec.get("optional", []))
    missing = [k for k in spec.get("required", []) if k not in step]
    if extra or missing:
        return None, f"{kinds[0]}: " + "; ".join([f"unknown key {k!r}" for k in sorted(extra, key=str)] +
                                                [f"needs {k}" for k in missing])
    return kinds[0], None


def validate(chain, role=None) -> list[str]:
    """Problems with a chain for a role (default its own): unknown tools, tools the role may not use, unknown variables,
    too many steps, too deep, bad conditions (including matches patterns over 200 characters)."""
    role = role or chain.role
    schema = _schema()
    why = []
    extra = [k for k in chain.keys if k not in schema["chain"]["keys"]]
    if extra:
        why.append(f"unknown keys: {', '.join(extra)}")
    if not NAME.fullmatch(chain.name):
        why.append("name: lowercase letters, digits and _ (at most 48)")
    if chain.role not in ROLES:
        why.append(f"role: one of {', '.join(ROLES)}")
    if role not in ROLES:
        why.append(f"unknown role {role!r}")
        return why
    inputs = chain.inputs
    if not isinstance(inputs, dict) or not all(isinstance(k, str) and VAR.fullmatch(k) for k in inputs):
        why.append("inputs: a mapping of names to defaults")
        inputs = {}
    if not isinstance(chain.steps, list) or not chain.steps:
        why.append("steps: a non-empty list")
        return why
    ctx = {"count": 0, "role": role, "why": why, "known": set(inputs), "schema": schema["steps"],
           "max_steps": int(_get("max_steps")), "max_depth": int(_get("max_depth"))}
    _walk(chain.steps, "steps", 0, ctx)
    return why


def _check_refs(refs, at, ctx):
    for r in refs:
        base = r.split(".")[0]
        if base not in ctx["known"]:
            ctx["why"].append(f"{at}: unknown variable ${{{base}}}")


def _walk(steps, where, depth, ctx):
    why = ctx["why"]
    if not isinstance(steps, list) or not steps:
        why.append(f"{where}: a non-empty list of steps")
        return
    if depth > ctx["max_depth"]:
        why.append(f"{where}: nested deeper than chains.max_depth ({ctx['max_depth']})")
        return
    for i, s in enumerate(steps):
        at = f"{where}[{i}]"
        ctx["count"] += 1
        if ctx["count"] > ctx["max_steps"]:
            why.append(f"more than chains.max_steps ({ctx['max_steps']}) steps")
            ctx["count"] = float("-inf")
            return
        kind, bad = _kind(s, ctx["schema"])
        if bad:
            why.append(f"{at}: {bad}")
            continue
        if kind == "tool":
            name = s["tool"]
            t = _tools.CATALOG.get(name) if isinstance(name, str) else None
            if t is None:
                why.append(f"{at}: {name!r} is not in the tool catalog")
            elif name in NEVER:
                why.append(f"{at}: {name}: a chain never runs or proposes a chain, decides an action or pauses")
            elif ctx["role"] not in t.roles:
                why.append(f"{at}: {name} is not a {ctx['role']} tool")
            if not isinstance(s.get("args", {}), dict):
                why.append(f"{at}: args must be a mapping")
            _check_refs(_template_refs(s.get("args") or {}), at, ctx)
            _name(s, "as", at, ctx)
        elif kind in ("if", "while"):
            try:
                tree = parse_cond(s[kind])
                _check_refs(_refs(tree), at, ctx)
                guarded = [n for b in ("then", "else", "do") for n in _tool_steps(s.get(b))]
                if _sole_about(tree) and any(getattr(_tools.CATALOG.get(n), "grade", None) in ("heavy", "command")
                                             for n in guarded):
                    why.append(f"{at} {kind}: about may not be the sole guard on a heavy step (design 32 §5)")
            except ValueError as exc:
                why.append(f"{at} {kind}: {exc}")
            for branch in (("then", "else") if kind == "if" else ("do",)):
                if branch in s:
                    _walk(s[branch], f"{at}.{branch}", depth+1, ctx)
        elif kind == "for_each":
            src = str(s["for_each"]).strip()
            src = src[2:-1] if src.startswith("${") and src.endswith("}") else src
            if not SOURCE.fullmatch(src):
                why.append(f"{at}: for_each names a variable or var.field")
            else:
                _check_refs([src], at, ctx)
            _name({"as": s.get("as", "item")}, "as", at, ctx)
            _walk(s["do"], f"{at}.do", depth+1, ctx)
        elif kind == "set":
            _check_refs(_template_refs(s["value"]), at, ctx)
            _name(s, "set", at, ctx)
        else:
            _check_refs(_template_refs(s["stop"]), at, ctx)


def _name(s, key, at, ctx):
    if key not in s:
        return
    if not isinstance(s[key], str) or not VAR.fullmatch(s[key]):
        ctx["why"].append(f"{at}: {key} must be a variable name")
    else:
        ctx["known"].add(s[key])


def _tool_steps(steps):
    for s in steps if isinstance(steps, list) else ():
        if isinstance(s, dict):
            if "tool" in s:
                yield s["tool"]
            for key in ("then", "else", "do"):
                yield from _tool_steps(s.get(key))


def risk(chain) -> str:
    """The Decision risk from the chain's highest-grade step: deletes when the catalog says so, heavy or command ->
    spends, else safe."""
    names = list(_tool_steps(chain.steps))
    if any(n in _tools.DELETES for n in names):
        return "deletes"
    grades = {getattr(_tools.CATALOG.get(n), "grade", None) for n in names}
    return "spends" if grades & {"heavy", "command"} else "safe"


# Running ------------------------------------------------------------------------------------------------------------

class _Halt(Exception):
    def __init__(self, status, message, where=None, action=None):
        super().__init__(message)
        self.status, self.message, self.where, self.action = status, message, where, action


def _path(where):
    return "/".join(f"#{f['n']}" if isinstance(f, dict) else str(f) for f in where or ()) or "-"


class _Run:
    def __init__(self, chain, db, run_id, vars, state, stop=None):
        self.chain, self.db, self.run_id, self.vars, self.log = chain, db, run_id, vars, []
        self.stop = stop or threading.Event()
        self.iterations, self.spent = int(state.get("iterations") or 0), float(state.get("seconds") or 0)
        self.pending = state.get("action")
        self.began = _clock()
        self.most_seconds, self.most_iterations = float(_get("max_seconds")), int(_get("max_iterations"))
        self._facts = None
        self.habit = _habit_run_of(db, chain.name, run_id)   # an approved habit's run (mechanism 12), else None
        self.guards = []   # (statements, about) per enclosing grammar guard: act() checks each before a tool step

    def elapsed(self):
        return self.spent+_clock()-self.began

    def note(self, where, kind, text, end=False):
        line = lucy_store.mask_text(f"{_path(where)} {text}".replace("\n", " "))[0][:400]   # one journal line per step
        self.log.append(line)
        with self.db:
            lucy_journal.record_now(self.db, "chain", kind, f"{self.chain.name}: {line}", key=self.run_id, end=end,
                                    refs={"run": self.run_id})

    def limits(self, where):
        """The cheap checks, also run per condition term and per loop iteration: wall time and the stop flag (the
        runner sets it on F12 or task_cancel)."""
        if self.elapsed() > self.most_seconds:
            raise _Halt("failed", f"max_seconds ({self.most_seconds:g}s) reached", where)
        if self.stop.is_set():
            raise _Halt("cancelled", "stopped by the runner (F12 or cancel)", where)

    def gate(self, where):
        self.limits(where)
        if lucy_pause.blocks(self.db, "task"):
            raise _Halt("paused", "paused (F12): waits for resume", where)
        row = self.db.execute("SELECT state FROM tasks WHERE id=?", (self.run_id,)).fetchone()
        if row is not None and row[0] == "cancelled":
            raise _Halt("cancelled", "cancelled by owner", where)

    def tick(self, where):
        self.limits(where)
        self.iterations += 1
        if self.iterations > self.most_iterations:
            raise _Halt("failed", f"max_iterations ({self.most_iterations}) reached", where)

    def block(self, steps, where, resume=None):
        first = resume[0] if resume else 0
        for i in range(first, len(steps)):
            self.step(steps[i], where+[i], resume[1:] if resume and i == first else None)

    def step(self, s, where, resume):
        try:
            if resume == []:
                resume = None
                if self.pending is not None and "tool" in s:
                    return self.tool(s, where, decided=True)
            if resume is None:
                self.gate(where)
            kind = next(k for k in ("tool", "if", "for_each", "while", "set", "stop") if k in s)
            if kind == "tool":
                return self.tool(s, where)
            getattr(self, "_"+kind)(s, where, resume)
        except ValueError as exc:
            raise _Halt("failed", str(exc), where) from None

    def cond(self, expr, where):
        return evaluate(expr, self.vars, lambda: self.limits(where), facts=self.facts)

    def guarded(self, expr, where):
        """(holds, frame): the condition's value and, when it uses grammar operators, its guard frame (the statements
        that made them hold, whether about was used) for the steps under it; frame None for a plain condition."""
        ops = _grammar(parse_cond(expr))
        if not ops:
            return self.cond(expr, where), None
        f = self.facts()
        f.used = []
        ok = self.cond(expr, where)
        return ok, (list(f.used), "about" in ops)

    def under(self, frame, steps, where, rest):
        if frame is None:
            return self.block(steps, where, rest)
        self.guards.append(frame)
        try:
            self.block(steps, where, rest)
        finally:
            self.guards.pop()

    def facts(self):
        """The run's read-only facts (knowledge/facts.py), opened on its first grammar operator; closed by run()."""
        if self._facts is None:
            import lucytop.knowledge.facts as lucy_facts
            self._facts = lucy_facts.Facts()
        return self._facts

    def tool(self, s, where, decided=False):
        name, role = s["tool"], self.chain.role
        t = _tools.CATALOG.get(name)
        if t is None or name in NEVER or role not in t.roles:
            raise ValueError(f"{name}: not a {role} tool")
        for used, about in self.guards:
            if not act(s, used, about):
                raise _Halt("failed", f"{name}: refused: its grammar guard rests on no statement that may act "
                                      f"(design 33 §F act)", where)
        if decided:
            out = self.carry(name, where)
        else:
            args = render(s.get("args") or {}, self.vars)
            if self.habit is not None and self.habit["steps"].get(_path(where)) != step_hash(name, args):
                withdraw(self.db, self.chain.name, f"step {_path(where)} {name} {HABIT_CHANGED}")
                raise _Halt("failed", f"{name}: {HABIT_CHANGED}", where)
            out = self.alone(name, args, t.grade, where) if (
                self.habit is not None and t.grade not in DIRECT[role] and runs_alone(name, args)) else None
            if out is not None:
                pass
            elif t.grade not in DIRECT[role]:
                aid = self.ask(name, args, t.grade, where)
                self.note(where, "approval", f"tool {name} waits on decision #{aid}")
                raise _Halt("waiting", f"waits on decision #{aid}", where, aid)
            else:
                out = self.call(name, args)
                self.limits(where)
                self.note(where, "action", f"tool {name} {json.dumps(args, default=str, ensure_ascii=False)[:200]} → "
                                           f"{out[:160]}")
        if out.startswith("Error"):
            raise ValueError(f"{name}: {out}")
        if s.get("as"):
            self.vars[s["as"]] = out

    def call(self, name, args, aid=None):
        """One step's tool through dispatch, on the machine bus as the chain's: it answers the decision that allowed it
        (aid), else what started the run."""
        import lucytop.plane.turns as lucy_turns
        now = lucy_message.current()
        return lucy_turns.called(name, args, lambda: _tools.dispatch(name, args, role=self.chain.role), src=f"tasks:{self.chain.name}",
                                 lead=(lambda db: lucy_message.about(db, f"action:{aid}", ("action.*",))) if aid else
                                 lambda db: lucy_message.cause_now(db) if now is not None else None)

    def alone(self, name, args, grade, where):
        """An approved habit's step that can be undone, run without asking: a command as its exact argv (shell-free,
        bounded by what is left of chains.max_seconds), any other tool through dispatch."""
        if grade == "command":
            out = _argv_run(_argv((args or {}).get("cmd") if isinstance(args, dict) else args),
                            max(1.0, self.most_seconds-self.elapsed()))
        elif name == "service_control":
            out = _restart(args)
            if out is None:   # the live re-check failed: asked, as any other service act
                return None
        else:
            out = self.call(name, args)
        self.limits(where)
        self.note(where, "action", f"tool {name} {json.dumps(args, default=str, ensure_ascii=False)[:200]} (habit) → "
                                   f"{out[:160]}")
        return out

    def ask(self, name, args, grade, where):
        """The Decision for a step the role may not run directly (request_tool's rules: kind command for a command
        tool, else tool; risk from the catalog, never from the chain)."""
        title = f"{self.chain.name}: {name} {json.dumps(args, default=str, sort_keys=True)}"[:120]
        r = "deletes" if name in _tools.DELETES else "safe" if grade == "read" else "spends"
        return lucy_actions.propose(self.db, "command" if grade == "command" else "tool", title, r,
                                    f"chain:{self.chain.name}",
                                    {"tool": name, "args": args, "why": f"chain {self.chain.name} step {_path(where)}",
                                     "run": self.run_id, "chain": self.chain.name, "step": _path(where)})

    def carry(self, name, where):
        """The decided step: run an approved tool once (never a command), or end the run."""
        aid, self.pending = self.pending, None
        a = lucy_actions.get(self.db, aid)
        if a is None or a.payload.get("run") != self.run_id or a.payload.get("tool") != name:
            raise _Halt("rejected", f"decision #{aid} is gone or not this step's", where)
        if a.state == "proposed":
            raise _Halt("waiting", f"waits on decision #{aid}", where, aid)
        if a.state in ("rejected", "expired", "stale"):
            self.note(where, "approval", f"decision #{aid} {a.state}")
            raise _Halt("rejected", f"decision #{aid} {a.state}", where)
        if a.kind == "command":
            if a.state != "done":
                raise ValueError(f"command #{aid} {a.state}: {a.note or 'no reason'}")
            self.note(where, "approval", f"command #{aid} {HANDED}")
            return HANDED
        if a.state != "approved":
            raise ValueError(f"decision #{aid} outcome unknown ({a.state})")
        if not lucy_actions.start(self.db, aid, check=lambda x: None if x.args_hash == lucy_actions.digest(x.payload)
                                  else "arguments changed since approval"):
            if lucy_actions.get(self.db, aid).state == "approved":
                raise _Halt("waiting", f"decision #{aid} approved; waits for resume", where, aid)
            raise _Halt("rejected", f"decision #{aid} {lucy_actions.get(self.db, aid).state}", where)
        out = self.call(name, a.payload.get("args") or {}, aid)
        ok = not out.startswith("Error")
        lucy_actions.finish(self.db, aid, ok, result_ref=self.run_id, note="" if ok else out[:200])
        self.note(where, "action", f"tool {name} (decision #{aid}) → {out[:160]}")
        return out

    def _if(self, s, where, resume):
        frame = None
        if resume:
            branch, rest = resume[0], resume[1:]
            if _grammar(parse_cond(s["if"])):   # a grammar guard is checked again on resume: its facts may have moved
                ok, frame = self.guarded(s["if"], where)
                if ("then" if ok else "else") != branch:
                    raise _Halt("failed", f"if {s['if']}: no longer leads to {branch}", where)
        else:
            ok, frame = self.guarded(s["if"], where)
            branch, rest = ("then" if ok else "else"), None
            self.note(where, "action", f"if {s['if']} → {branch}")
        if s.get(branch):
            self.under(frame, s[branch], where+[branch], rest)

    def items(self, source):
        src = str(source).strip()
        src = src[2:-1] if src.startswith("${") and src.endswith("}") else src
        v = resolve(src, self.vars)
        j = _json(v)
        if isinstance(j, list):
            return j
        if isinstance(v, str):
            return [line for line in v.splitlines() if line.strip()]
        raise ValueError(f"for_each: {src} is not a list or text")

    def _for_each(self, s, where, resume):
        if resume:
            items, n, rest = resume[0]["items"], int(resume[0]["n"]), resume[1:]
        else:
            items, n, rest = self.items(s["for_each"]), 0, None
            self.note(where, "action", f"for_each {s['for_each']}: {len(items)} items")
        name = s.get("as") or "item"
        while n < len(items):
            if rest is None:
                self.tick(where)
            self.vars[name] = items[n]
            self.block(s["do"], where+[{"items": items, "n": n}], rest)
            rest, n = None, n+1

    def _while(self, s, where, resume):
        n, rest = (int(resume[0]["n"]), resume[1:]) if resume else (0, None)
        while True:
            if rest is None:
                ok, frame = self.guarded(s["while"], where)
                self.note(where, "action", f"while {s['while']} → {ok} (#{n})")
                if not ok:
                    return
                self.tick(where)
            else:
                frame = None
                if _grammar(parse_cond(s["while"])):   # resumed inside the loop: its grammar guard must still hold
                    ok, frame = self.guarded(s["while"], where)
                    if not ok:
                        raise _Halt("failed", f"while {s['while']}: no longer holds", where)
            self.under(frame, s["do"], where+[{"n": n}], rest)
            rest, n = None, n+1

    def _set(self, s, where, resume):
        self.vars[s["set"]] = v = render(s["value"], self.vars)
        self.note(where, "action", f"set {s['set']} = {_text(v)[:160]}")

    def _stop(self, s, where, resume):
        raise _Halt("stopped", _text(render(s["stop"], self.vars)), where)


def run(chain, inputs, run_id, *, db=None, resume=None, stop=None) -> ChainResult:
    """Run a chain (or resume it from ChainResult.resume) with no model call. status: done, stopped (a stop step;
    its message is the last log line), waiting (pending_action names the Decision), rejected, failed (the log names the
    step path), paused (F12, before a step), cancelled (the run was cancelled)."""
    if db is None:
        with lucy_store.connect() as db:
            return run(chain, inputs, run_id, db=db, resume=resume, stop=stop)
    state = dict(resume or {})
    problems = validate(chain, chain.role)
    vars = dict(state["vars"]) if resume else {**(chain.inputs if isinstance(chain.inputs, dict) else {}),
                                               **lucy_store.mask_lines({k: v for k, v in (inputs or {}).items()
                                                                        if isinstance(chain.inputs, dict) and k in chain.inputs})}
    r = _Run(chain, db, run_id, vars, state, stop)
    if problems:
        r.note(None, "error", "refused: " + "; ".join(problems)[:300], end=True)
        return ChainResult("failed", lucy_store.mask_lines(vars), r.log)
    if not resume:
        r.note(None, "request", f"chain {chain.name} started")
    try:
        r.block(chain.steps, [], state.get("at") if resume else None)
        status, message, where, action = "done", "done", None, None
    except _Halt as h:
        status, message, where, action = h.status, h.message, h.where, h.action
    except Exception as exc:
        status, message, where, action = "failed", f"{type(exc).__name__}: {exc}", None, None
    finally:
        if r._facts is not None:
            r._facts.close()
    vars = lucy_store.mask_lines(r.vars)
    keep = status in ("waiting", "paused")
    if status != "waiting" or action is None:
        r.note(where, "error" if status == "failed" else "reply",
               f"{status}: {message}" if status != "stopped" else f"stop: {message}", end=not keep)
    if status == "stopped":
        r.log.append(lucy_store.mask_text(message)[0])
    state = {"at": where, "vars": vars, "iterations": r.iterations, "seconds": r.elapsed(),
             "action": action if status == "waiting" else None} if keep else None
    return ChainResult(status, vars, r.log, action if status == "waiting" else None, state)


class Call:
    """One chain run on its own thread and store connection, held by the task runner like a model call: poll() is
    None until it ends (then its ChainResult); cancel() sets the stop flag the run checks before each step, per
    condition term and per loop iteration, and after each tool call (a tool call itself is bounded and runs out)."""

    def __init__(self, chain, inputs, run_id, resume=None):
        self.stop, self.result = threading.Event(), None
        self.thread = threading.Thread(target=lucy_message.carried(self._work), args=(chain, inputs, run_id, resume), daemon=True,
                                       name=f"lucytop-chain-{run_id}")
        self.thread.start()

    def _work(self, chain, inputs, run_id, resume):
        try:
            with lucy_store.connect() as db:
                got = run(chain, inputs, run_id, db=db, resume=resume, stop=self.stop)
        except Exception as exc:
            got = ChainResult("failed", {}, [lucy_store.mask_text(f"{type(exc).__name__}: {exc}")[0][:400]])
        self.result = got

    def poll(self):
        return self.result

    def cancel(self):
        self.stop.set()

    def wait(self, timeout=None):
        self.thread.join(timeout)
        return self.result


# Shortcuts ----------------------------------------------------------------------------------------------------------

def _doc(name):
    return f"chain:{name}"


def digest(chain) -> str:
    return hashlib.sha256(json.dumps(as_dict(chain), sort_keys=True, default=str).encode()).hexdigest()


def _row(db, name):
    return db.execute("SELECT text, at, meta FROM documents WHERE id=? AND kind='chain'", (_doc(name),)).fetchone()


def approved(db, name) -> Chain | None:
    """The approved shortcut by name, or None."""
    row = _row(db, str(name))
    return None if row is None else load(row["text"])


def base(db, name) -> str | None:
    """The approved version's hash: what an edit proposes against (None for a new shortcut)."""
    row = _row(db, name)
    return None if row is None else json.loads(row["meta"] or "{}").get("hash")


def shortcuts(db) -> list:
    """[(Chain, approved at)] by name."""
    return [(load(r["text"]), r["at"]) for r in db.execute("SELECT text, at FROM documents WHERE kind='chain' ORDER BY ref")]


HABIT_TTL = 14*86400   # a habit's Decision waits this long for the owner (not actions.ttl_seconds' hour: a habit is
                       # proposed by the librarian, not asked for, and the owner decides it at leisure)


def propose(db, text, why, source="lucy", habit=None) -> int:
    """Validate a chain and create its Decision (kind shortcut, risk from its highest-grade step); never runs it.
    habit: {kind, irreversible} for a habit (mechanism 12; the librarian's): its card names the irreversible steps."""
    chain = load(text)
    problems = validate(chain, chain.role)
    if problems:
        raise ValueError("; ".join(problems[:6]))
    why = str(why or "").strip()[:300]
    b = base(db, chain.name)
    head = f"shortcut {chain.name}: {chain.purpose or why}"
    if habit:
        asks = ", ".join(habit.get("irreversible") or ())
        head = f"habit {chain.name}: {chain.purpose}" + (f" ⚠ asks you every time: {asks}" if asks else "")
    return lucy_actions.propose(db, "shortcut", head[:120], risk(chain), source,
                                {"name": chain.name, "chain": as_dict(chain), "why": why, "base": b,
                                 **({"habit": dict(habit)} if habit else {})}, target_base=b,
                                ttl=HABIT_TTL if habit else None)


CHANGED = "Changed since this draft — ask Lucy again"


def check(a) -> str | None:
    """Why an approved shortcut must not be stored (stale): the approved version moved since it was proposed, or the
    chain no longer validates."""
    p = a.payload
    try:
        chain = from_dict(p.get("chain"))
    except ValueError as exc:
        return str(exc)
    if chain.name != p.get("name"):
        return "the shortcut's name changed"
    with lucy_store.connect() as db:
        if base(db, chain.name) != p.get("base"):
            return CHANGED
    problems = validate(chain, chain.role)
    return "; ".join(problems[:6]) if problems else None


def save(db, a) -> str:
    """Store an approved shortcut Decision: the document chain:<name> and its active versions row, journaled."""
    import lucytop.lucy.settings as lucy_settings
    chain = from_dict(a.payload["chain"])
    text = yaml.safe_dump(as_dict(chain), sort_keys=False, allow_unicode=True)
    now = time.time()
    habit = a.payload.get("habit")
    if isinstance(habit, dict):   # mechanism 12: what the owner approved, args-hashed per step
        habit = {"kind": habit.get("kind"), "at": now, "steps": {_path([i]): step_hash(s["tool"], s.get("args") or {})
                                                                 for i, s in enumerate(chain.steps) if "tool" in s}}
    with db:
        db.execute("UPDATE versions SET active=0 WHERE kind=?", (_doc(chain.name),))
        db.execute("INSERT INTO versions(kind,version,created,body,active,metrics) VALUES(?,?,?,?,1,?)",
                   (_doc(chain.name), str(time.time_ns()), now, text, json.dumps({"action": a.id})))
        db.execute("INSERT OR REPLACE INTO documents(id,kind,ref,host,at,text,meta) VALUES(?,?,?,?,?,?,?)",
                   (_doc(chain.name), "chain", chain.name, lucy_store.local_host(), now, text,
                    json.dumps({"hash": digest(chain), "action": a.id, "role": chain.role,
                                **({"habit": habit} if isinstance(habit, dict) else {})})))
        lucy_settings.journal(db, f"shortcut {chain.name} approved (#{a.id})")
    lucy_store.publish(db, "chain.saved", "control", {"name": chain.name, "action": a.id}, item=f"chain:{chain.name}")
    return f"saved shortcut ★ {chain.name}"


# Habits (doc 51 mechanism 12) ---------------------------------------------------------------------------------------

def _argv(cmd):
    try:
        return shlex.split(str(cmd or ""))
    except ValueError:
        return [str(cmd or "")]


def step_hash(tool, args) -> str:
    """The approved form of a habit step (args-hashed, pinned): sha256 of [tool, args] as sorted JSON, a command's
    (run_command) args as its exact argv, so any change of the argv is another hash."""
    if _tools.CATALOG.get(tool) is not None and _tools.CATALOG[tool].grade == "command":
        args = {"argv": _argv(args.get("cmd") if isinstance(args, dict) else args)}
    return hashlib.sha256(json.dumps([tool, args], sort_keys=True, default=str).encode()).hexdigest()


def irreversible(tool, args) -> list:
    """The irreversible verbs (IRREVERSIBLE) a step names by its tool or a word of its args: it asks every time."""
    words = set(re.split(r"[^\w.@-]+", f"{tool} {json.dumps(args, default=str)}".casefold()))   # /bin/rm -> bin, rm
    return [verb for verb, names in IRREVERSIBLE.items() if words & set(names)]


def undoable(argv) -> bool:
    """True only when a command's whole argv has one of the undoable shapes: Lazy's read-only CHECKS or UNDOABLE."""
    import os
    import lucytop.lazy.terminal as lazy_terminal
    if not argv:
        return False
    head = (os.path.basename(argv[0]), *argv[1:])
    shapes = [(os.path.basename(c[0]), *c[1:]) for c in lazy_terminal.CHECKS.values()]+list(UNDOABLE)
    return any(len(shape) == len(head) and all(want == got or (want == ARG and got and not got.startswith("-"))
                                               for want, got in zip(shape, head)) for shape in shapes)


def runs_alone(tool, args) -> bool:
    """An approved habit's step above its role's grades runs without asking only when it names no irreversible verb
    and, for a command, its argv is undoable(), for service_control only as SERVICE_ALONE on a label the never-touch
    list allows (its live re-check follows, _restart); anything else asks the owner every time (Law 1)."""
    if irreversible(tool, args):
        return False
    if tool == "service_control":
        import lucytop.ui.services as lucy_services
        a = args if isinstance(args, dict) else {}
        return (a.get("action") == SERVICE_ALONE["action"] and lucy_services.domain_kind(a.get("domain")) == SERVICE_ALONE["domain"]
                and lucy_services.refusal(a.get("label"), a.get("domain"), a.get("action")) is None)
    t = _tools.CATALOG.get(tool)
    if tool == "tool_run_heavy" or (t is not None and t.grade == "heavy" and tool not in _tools.CATALOG):
        return False   # a heavy folder tool: nothing here knows whether what it does can be undone
    if t is not None and t.grade == "command":
        return undoable(_argv(args.get("cmd") if isinstance(args, dict) else args))
    return True


def _restart(args):
    """A habit's restart of your own agent (SERVICE_ALONE): the live re-check (running or loaded), then ui/services.py
    act() (re-checked again, the fixed launchctl kickstart -k, journaled, service.action). None when the re-check fails
    (nothing ran: the step asks); else the act's outcome, "Error: ..." when it failed."""
    import lucytop.ui.services as lucy_services
    label, domain = args.get("label"), args.get("domain")
    try:
        state, _ = lucy_services.live_state(label, domain)
    except lucy_services.Unknown:
        return None
    if state not in lucy_services.NEEDS["restart"]:
        return None
    got = lucy_services.act(label, domain, "restart", state, by="habit")
    return got.text if got.ok else "Error: "+got.text


def _argv_run(argv, seconds):
    """An approved habit's command, its exact argv: no shell, no input, bounded; its output masked and capped."""
    if not argv:
        return "Error: no command"
    try:
        got = subprocess.run(argv, shell=False, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=seconds)
    except (OSError, subprocess.SubprocessError) as exc:
        return f"Error: {type(exc).__name__}: {exc}"
    out = _tools.cap(f"exit {got.returncode}: {(got.stdout or '')+(got.stderr or '')}".strip())
    return out if got.returncode == 0 else "Error: "+out


def habits(db) -> list:
    """[(name, habit)] of the approved habits not withdrawn ({kind, at, steps})."""
    out = []
    for name, meta in db.execute("SELECT ref, meta FROM documents WHERE kind='chain' AND json_extract(meta, '$.habit') "
                                 "IS NOT NULL AND json_extract(meta, '$.habit.withdrawn') IS NULL ORDER BY ref"):
        h = json.loads(meta or "{}").get("habit")
        if isinstance(h, dict) and isinstance(h.get("steps"), dict):
            out.append((name, h))
    return out


def _habit_run_of(db, name, run_id):
    """The approved habit of a run that the habit itself queued (tasks meta habit), else None: a voice's chain_run of
    the same shortcut keeps the ordinary grades."""
    row = db.execute("SELECT input FROM tasks WHERE id=?", (run_id,)).fetchone()
    try:
        queued = (json.loads(row[0] or "{}").get("meta") or {}).get("habit") if row else None
    except (TypeError, ValueError, AttributeError):
        queued = None
    return next((h for n, h in habits(db) if n == name), None) if queued else None


def withdraw(db, name, why) -> bool:
    """A habit withdrawn (a bad outcome, a changed step): kept, never deleted, no longer run; a new proposal brings it
    back once the owner approves it. Journaled, bus habit.withdrawn."""
    row = _row(db, name)
    meta = json.loads(row[2] or "{}") if row else {}
    if not isinstance(meta.get("habit"), dict) or meta["habit"].get("withdrawn"):
        return False
    meta["habit"] = {**meta["habit"], "withdrawn": time.time(), "why": lucy_store.mask_text(str(why))[0][:200]}
    with db:
        db.execute("UPDATE documents SET meta=? WHERE id=?", (json.dumps(meta), _doc(name)))
        lucy_journal.record_now(db, "librarian", "finding", f"habit {name} withdrawn: {meta['habit']['why']}",
                                refs={"habit": name})
        lucy_store.publish(db, "habit.withdrawn", "librarian", {"name": name, "why": meta["habit"]["why"]}, commit=False)
    return True


def habit_run(db, kind) -> str | None:
    """The approved habit for this kind of surprise (knowledge/surprise.py kind) queued on the task runner as run
    chain:<name> (meta habit: its exact steps run alone) and published as habit.run; its name, or None when there is
    none or F12 pauses (then the surprise is raised as before)."""
    if lucy_pause.blocks(db, "task"):
        return None
    for name, h in habits(db):
        if h.get("kind") == kind:
            import lucytop.plane.tasks as lucy_tasks
            role = (json.loads(_row(db, name)[2] or "{}").get("role")) or "task"
            run = lucy_tasks.queue_chain(db, name, {}, role, habit=kind)
            lucy_store.publish(db, "habit.run", "librarian", {"name": name, "kind": kind, "run": run})
            return name
    return None
