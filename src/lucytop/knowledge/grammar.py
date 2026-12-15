"""The grammar of thought (design 32, plan 29 Task 7b): every thought is a Statement with two faces.

- The narrative face (`text`) is a plain sentence, always present. Plain language is always a valid statement:
  parse() never fails, and a line that isn't in the compact form is kept as text only.
- The formal face is optional and partial: role-tagged terms (rel, subj, obj, of, for_, from_, in_, when, tense,
  not_, conf, status, plus any other named role in `extra`) that code tests exactly with match() and may_act().
- The compact form, one line each: `subject relation object {role: value, ...}`. The relation is the first core
  relation (CORE) after the subject; otherwise it is an open verb (the word after the subject, the subject taking any
  number that follows it, as in `step 2 uses ...`), recognised only when the line carries roles or the verb has an
  underscore (`slows_down`), so ordinary prose stays prose. `when: was|is|will` is the tense.
- A lens, not a storage format (design 32 §15): nothing here reads or writes a store. Identity comes from the
  collector's keys; the latest reading wins and soft statements fade with memory decay, so there is no belief
  revision here; aggregation and arithmetic stay in code. No model is ever called and nothing is evaluated.
- The narrators (design 32 §11, §13): narrate(records, mapping) over nested JSON records, where a mapping is a template
  statement in the compact form with paths (`${items[].port}`; arrays yield several statements, several templates
  yield several statements per record) or a graph mapping (node labels -> is_a, relationship types -> the relation);
  narrate_rows(rows, mapping) for SQL-like rows, with columns and templates from config/data/narratives.yaml.
  A mapping may also `match` (column -> regex: only fully matching records, their named groups joining the record),
  `find` (every match of a regex in a field, as an array) and spread `roles_from` (a field's mapping as more roles).
  A record no template can say anything about falls back to one plain sentence, so nothing is lost. Every value
  taken from a record is masked (store.mask_text) and capped before it leaves this module; records, statements, path
  depth and term length are bounded (MAX_*).
- The mappings are data (narratives(); format config/data/schemas/narratives.yaml): every narrator, the way a relation
  reads in a sentence (be, verbs), the state of mind's perceptions of collector jobs (perceive rules, knowledge/mind.py)
  and the phrasing of the catalog's and the recipes' statements (tool_statements, recipe_statements build the records
  only); a `prose: true` source is plain sentences with ${path}s (the norms' rule text, knowledge/norms.py). A personal copy <data folder>/narratives.yaml wins as a whole when valid; a broken one is refused with its
  reasons (narratives_status) and the shipped file keeps working. Narratives always exist (I1): without any mapping a
  relation reads as its words and a record as one plain sentence. Saving a copy is lucy_settings' (file target
  data/narratives.yaml); this module only reads and checks."""
import dataclasses
import functools
import itertools
import json
import os
import re
import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass, field

import lucytop.core.config as lucy_config
import lucytop.plane.store as store

CORE = ("is_a", "has", "part_of", "same_as", "about", "supports", "contradicts", "derived_from", "follows", "runs",
        "listens_on", "serves", "contains", "like", "example_of")
# Analogies and examples (plan 42 T4b, the concepts amendment): `x like y {because: ...}` and `x example_of y` are core
# relations, but always hypotheses: never may_act and never confirmed, whoever says them. `like` is a relation only
# with a role block (bare prose such as "it looks like rain" stays a sentence).
HYPOTHESES_ONLY = ("like", "example_of")
STATUS = ("fact", "hypothesis", "confirmed", "contradicted", "retired")
TENSES = ("was", "is", "will")
CLAUSES = ("because", "if", "so_that", "although", "after", "before")   # `when` is the time role (and the tense)
ACTORS = ("collector", "index", "owner")   # the only evidence a statement may act on or be confirmed by (design 32 §6)
NARRATIVES = "config/data/narratives.yaml"
NARRATIVES_SCHEMA = "config/data/schemas/narratives.yaml"
TARGET = "data/narratives.yaml"   # its file target in lucy_settings (Settings e, propose kind file)

# Safety bounds: a narrator never returns more than these, however large the result it reads. The defaults; each is
# the setting thought.grammar.max_<name> (limit_of). A narrate call visits at most 4 x max_statements templates.
MAX_RECORDS, MAX_STATEMENTS, MAX_DEPTH = 1000, 1000, 8
MAX_WORK = MAX_STATEMENTS*4   # template visits per narrate call (array items expanded, statements tried)
MAX_TERM, MAX_TEXT, MAX_ROLES, MAX_FIELDS = 200, 1000, 16, 40
_DEFAULTS = {"records": MAX_RECORDS, "statements": MAX_STATEMENTS, "depth": MAX_DEPTH, "term": MAX_TERM, "text": MAX_TEXT,
             "roles": MAX_ROLES, "fields": MAX_FIELDS}


_LIMITS = [0.0, {}]   # [when read, {name: value}]: re-read at most once a second (parse runs per line)


def limit_of(name):
    """thought.grammar.max_<name>, else its default above (re-read at most once a second, as settings apply)."""
    now = time.monotonic()
    if now-_LIMITS[0] > 1.0:
        _LIMITS[:] = [now, {k: lucy_config.number(f"thought.grammar.max_{k}", v) for k, v in _DEFAULTS.items()}]
    return _LIMITS[1][name]

_ROLE_FIELDS = (("of", "of"), ("for", "for_"), ("from", "from_"), ("in", "in_"))
_ALIASES = {"for_": "for", "from_": "from", "in_": "in", "not_": "not"}
_TRUE, _FALSE = ("true", "yes"), ("false", "no")

_PLACEHOLDER = re.compile(r"\$\{([^{}\s]+)\}")
_HOLD = re.compile("(\\d+)")
_ROLES_AT_END = re.compile(r"([^{}]*?)\s*\{([^{}]*)\}")
_ROLE = re.compile(r"([A-Za-z_]\w*)\s*:\s*(.*)", re.S)
_ROLE_SPLIT = re.compile(r",\s*(?=[A-Za-z_]\w*\s*:)")
_VERB = re.compile(r"[a-z][a-z0-9_]*")


@dataclass
class Statement:
    text: str
    rel: str | None = None
    subj: str | None = None
    obj: str | None = None
    of: str | None = None
    for_: str | None = None
    from_: str | None = None
    in_: str | None = None
    when: str | None = None
    tense: str | None = None
    not_: bool = False
    conf: float | None = None
    status: str | None = None
    extra: dict = field(default_factory=dict)   # any other named role, clauses (CLAUSES) included, as text

    def formal(self):
        """True when the statement has a formal face (a subject and a relation)."""
        return bool(self.subj and self.rel)


def _flat(text):
    """One line: control characters become spaces, runs of white space one space."""
    return " ".join("".join(ch if ch.isprintable() else " " for ch in text).split())


def _cap(text, most):
    return text if len(text) <= most else text[:most-1]+"…"


def is_core(st):
    return st.rel in CORE


# The compact form ---------------------------------------------------------------------------------------------------

def parse(line):
    """A Statement from one line. Never fails: a line not in the compact form is a text-only statement."""
    text = _cap(_flat("" if line is None else str(line)), limit_of("text"))
    try:
        st = _compact(text)
    except (ValueError, TypeError):
        st = None
    return st or Statement(text=text)


def _compact(text):
    held = []
    def hold(m):
        held.append(m.group(0))
        return f"{len(held)-1}"
    line = _PLACEHOLDER.sub(hold, text)
    head, roles = line, None
    if "{" in line or "}" in line:
        m = _ROLES_AT_END.fullmatch(line)
        if not m:
            return None
        head, roles = m.group(1), m.group(2)
    tokens = head.split()
    if len(tokens) < 2:
        return None
    pairs = []
    if roles is not None:
        for part in _ROLE_SPLIT.split(roles.strip()):
            m = _ROLE.fullmatch(part.strip())
            if not m or not m.group(2).strip():
                return None
            pairs.append((m.group(1), m.group(2).strip()))
    at = next((i for i, t in enumerate(tokens) if i and t in CORE and (t != "like" or roles is not None)), None)
    if at is None:   # an open verb: the word after the subject (and any number that follows the subject)
        at = 1
        while at < len(tokens) and tokens[at][0].isdigit():
            at += 1
        if at >= len(tokens) or not (_VERB.fullmatch(tokens[at]) or _HOLD.fullmatch(tokens[at])):
            return None
        if roles is None and "_" not in tokens[at]:
            return None   # bare prose: "the cat sat" is a sentence, not a statement
    restore = lambda s: _HOLD.sub(lambda m: held[int(m.group(1))], s) if s else None
    st = Statement(text="", subj=restore(" ".join(tokens[:at])), rel=restore(tokens[at]),
                   obj=restore(" ".join(tokens[at+1:])))
    keys = {k for k, _ in pairs}
    for key, value in pairs:
        value = restore(value)
        if key in ("of", "for", "from", "in"):
            setattr(st, dict(_ROLE_FIELDS)[key], value)
        elif key == "when":
            if value in TENSES and "tense" not in keys:
                st.tense = value
            else:
                st.when = value
        elif key == "tense":
            if value not in TENSES:
                return None
            st.tense = value
        elif key == "not":
            if value.casefold() not in _TRUE+_FALSE:
                return None
            st.not_ = value.casefold() in _TRUE
        elif key == "conf":
            st.conf = float(value)
            if not 0 <= st.conf <= 1:
                return None
        elif key == "status":
            if value not in STATUS:
                return None
            st.status = value
        else:
            st.extra[key] = value
    st.text = narrate(st)
    return st


def render(st):
    """The compact form `subj rel obj {role: value}`; a statement without a formal face renders as its text."""
    if not st.formal():
        return st.text
    roles = [(key, getattr(st, name)) for key, name in _ROLE_FIELDS]
    roles += [("when", st.when), ("tense", st.tense)] if st.when else [("when", st.tense)]
    roles += [("not", "true" if st.not_ else None), ("conf", None if st.conf is None else str(st.conf)),
              ("status", st.status)]
    roles += list(st.extra.items())
    shown = ", ".join(f"{k}: {v}" for k, v in roles if v not in (None, ""))
    head = " ".join(t for t in (st.subj, st.rel, st.obj) if t)
    return f"{head} {{{shown}}}" if shown else head


def clause(st, name):
    """The statement a clause role (`because`, `after`, ...) links to, or None."""
    value = st.extra.get(name)
    return None if value is None else parse(value)


def _verb(st):
    tense = TENSES.index(st.tense) if st.tense in TENSES else 1   # 0 was, 1 is, 2 will
    loaded = narratives_loaded()[0]
    _BE, _VERBS = loaded.get("be") or {}, loaded.get("verbs") or {}
    if st.rel in _BE:
        be = ("was", "is", "will be")[tense] if not st.not_ else ("was not", "is not", "will not be")[tense]
        return f"{be} {_BE[st.rel]}"
    if st.rel in _VERBS:
        now, past, base = _VERBS[st.rel]
        if st.not_:
            return (f"did not {base}", f"does not {base}", f"will not {base}")[tense]
        return (past, now, f"will {base}")[tense]
    verb = st.rel.replace("_", " ")
    return f"not {verb}" if st.not_ else verb


def _sentence(st):
    subject = st.subj + (f" of {st.of}" if st.of else "")
    out = f"{subject} {_verb(st)}" + (f" {st.obj}" if st.obj else "")
    out += (f" for {st.for_}" if st.for_ else "") + (f" in {st.in_}" if st.in_ else "")
    out += f" at {st.when}" if st.when else ""
    later = []
    for key, value in st.extra.items():
        if key in CLAUSES:
            sub = parse(value)
            later.append(f", {key.replace('_', ' ')} {_sentence(sub) if sub.formal() else sub.text}")
        else:
            out += f", {key.replace('_', ' ')} {value}"
    return out + "".join(later)


def narrate(what, mapping=None):
    """narrate(statement) -> a plain sentence; narrate(records, mapping) -> list[Statement] (see narrate_records)."""
    if isinstance(what, Statement):
        if not what.formal():
            return what.text
        tail = [what.status] if what.status else []
        tail += [f"confidence {what.conf:g}"] if what.conf is not None else []
        tail += [f"from {what.from_}"] if what.from_ else []
        return _cap(_sentence(what) + (f" ({', '.join(tail)})" if tail else "") + ".", limit_of("text"))
    if isinstance(what, str):
        return narrate(parse(what))
    return narrate_records(what, mapping)


# Patterns and truth -------------------------------------------------------------------------------------------------

def _source(value):
    return re.split(r"[@#:]", value, maxsplit=1)[0].casefold() if value else ""


def _same(value, want, key):
    if value in (None, ""):
        return False
    value, want = str(value).casefold(), str(want).casefold()
    return value == want or (key == "from" and _source(value) == want)


def match(st, pattern):
    """True when every role in the pattern holds: a value matches case-insensitively, a list means any of them, None
    means the role is empty; `when` matches the time or the tense, `from` its source too (`journal` for
    `journal#4812`), `conf` is a minimum, `text` a substring. A role the statement doesn't have never matches."""
    for key, want in (pattern or {}).items():
        key = _ALIASES.get(key, key)
        if key == "text":
            if str(want).casefold() not in st.text.casefold():
                return False
            continue
        if key == "not":
            if bool(st.not_) != bool(want):
                return False
            continue
        if key == "conf":
            try:
                if st.conf is None or st.conf < float(want):
                    return False
            except (TypeError, ValueError):
                return False
            continue
        if key == "when":
            values = [st.when, st.tense]
        elif key in ("rel", "subj", "obj", "of", "for", "from", "in", "tense", "status"):
            values = [getattr(st, dict(_ROLE_FIELDS).get(key, key))]
        else:
            values = [st.extra.get(key)]
        if want is None:
            if any(v not in (None, "") for v in values):
                return False
            continue
        wants = list(want) if isinstance(want, (list, tuple, set, frozenset)) else [want]
        if not any(_same(v, w, key) for v in values for w in wants):
            return False
    return True


def may_act(st):
    """Only a `fact` or `confirmed` statement with a formal face, whose evidence is the collector, an index or the
    owner, may drive an action (design 32 §6). A voice's or the model's statement never does, nor any HYPOTHESES_ONLY
    relation (an analogy or an example), whoever says it."""
    return st.formal() and st.status in ("fact", "confirmed") and _source(st.from_) in ACTORS and \
        st.rel not in HYPOTHESES_ONLY


def confirm(hypothesis, evidence):
    """The hypothesis confirmed by the evidence, when the evidence may act and says the same thing (subject, relation,
    object, negation); otherwise the hypothesis unchanged. Two voices agreeing confirm nothing."""
    key = lambda s: tuple((x or "").casefold() for x in (s.subj, s.rel, s.obj)) + (bool(s.not_),)
    if hypothesis.status != "hypothesis" or not hypothesis.formal() or not may_act(evidence) \
            or key(hypothesis) != key(evidence):
        return hypothesis
    done = dataclasses.replace(hypothesis, status="confirmed", from_=evidence.from_, extra=dict(hypothesis.extra))
    done.text = narrate(done)
    return done


# The narrators ------------------------------------------------------------------------------------------------------

@functools.lru_cache(maxsize=4096)
def _mask(text):
    return store.mask_text(text)[0]


def _value_text(value):
    """A record's value as one clean, masked, capped term."""
    if isinstance(value, bool):
        text = "true" if value else "false"
    elif isinstance(value, (list, tuple)):
        text = ", ".join(_value_text(v) if not isinstance(v, (dict, list, tuple)) else json.dumps(v, default=str)[:limit_of("term")]
                         for v in itertools.islice(value, limit_of("fields")))
    elif isinstance(value, dict):
        text = json.dumps(value, default=str)[:limit_of("term")*4]
    else:
        text = str(value)[:limit_of("term")*4]
    text = _flat(text).replace("{", "(").replace("}", ")")
    text = re.sub(r",(\s*[A-Za-z_]\w*\s*:)", r";\1", text)   # a value can't start a new role
    return _cap(_mask(text), limit_of("term"))


def _segments(path):
    return path.split(".")


def _walk(base, rest):
    for seg in _segments(rest) if rest else []:
        if isinstance(base, Mapping):
            base = base.get(seg)
        elif isinstance(base, (list, tuple)) and seg.isdigit():
            base = base[int(seg)] if int(seg) < len(base) else None
        else:
            return None
    return base


def _resolve(path, record, env):
    if len(_segments(path)) > limit_of("depth"):
        return None
    bound = max((p for p in env if path == p or path.startswith(p+".")), key=len, default=None)
    if bound is None:
        return _walk(record, path)
    return _walk(env[bound], path[len(bound)+1:])


def _unbound(paths, env):
    """The first array prefix (`items[]`) a template's paths use that isn't bound yet."""
    for path in paths:
        at = path.find("[]")
        while at >= 0:
            prefix = path[:at+2]
            if prefix not in env:
                return prefix
            at = path.find("[]", at+2)
    return None


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _fill(term, record, env, context_ok):
    """A template term with its paths filled in, or None when any path finds nothing. A whole-term path whose value
    is a bare number keeps its field (`port 5432`, not `5432`) when context_ok (subject and object)."""
    whole = _PLACEHOLDER.fullmatch(term.strip())
    if whole:
        value = _resolve(whole.group(1), record, env)
        if value is None or value == "":
            return None
        if context_ok and _number(value):
            name = next((s.replace("[]", "") for s in reversed(_segments(whole.group(1))) if not s.isdigit()), "")
            return _value_text(f"{name} {value}".strip())
        return _value_text(value)
    missing = []
    def one(m):
        value = _resolve(m.group(1), record, env)
        if value is None or value == "":
            missing.append(m.group(1))
            return ""
        return _value_text(value)
    out = _PLACEHOLDER.sub(one, term)
    return None if missing else _cap(out, limit_of("term"))


def _identifier(text):
    return re.sub(r"\W+", "_", (text or "").casefold()).strip("_") or None


def _expand(template, record, env, depth, out, work):
    if len(out) >= limit_of("statements") or work[0] <= 0:
        return
    work[0] -= 1
    terms = [template.subj, template.rel, template.obj, template.of, template.for_, template.from_, template.in_,
             template.when, *template.extra.values()]
    paths = [p for t in terms if t for p in _PLACEHOLDER.findall(t)]
    prefix = _unbound(paths, env)
    if prefix is not None:
        if depth >= limit_of("depth"):
            return
        items = _resolve(prefix[:-2], record, env)
        items = [] if items is None else items if isinstance(items, (list, tuple)) else [items]
        for item in itertools.islice(items, limit_of("statements")):
            _expand(template, record, {**env, prefix: item}, depth+1, out, work)
            if len(out) >= limit_of("statements") or work[0] <= 0:
                return
        return
    subj, rel = _fill(template.subj, record, env, True), _fill(template.rel, record, env, False)
    obj = _fill(template.obj, record, env, True) if template.obj else None
    rel = _identifier(rel) if rel and _PLACEHOLDER.search(template.rel) else rel
    if not subj or not rel or (template.obj and not obj):
        return
    roles = {name: _fill(getattr(template, name), record, env, False) if getattr(template, name) else None
             for name in ("of", "for_", "from_", "in_", "when")}
    extra = {}
    for key, value in itertools.islice(template.extra.items(), limit_of("roles")):
        value = _fill(value, record, env, False)
        if value:
            extra[key] = value
    st = dataclasses.replace(template, subj=subj, rel=rel, obj=obj, extra=extra, **roles)
    st.text = _cap(_mask(narrate(st)), limit_of("text"))
    out.append(st)


def _pairs(value, prefix, depth, out):
    if len(out) >= limit_of("fields"):
        return
    if isinstance(value, Mapping) and depth < limit_of("depth"):
        for key, item in itertools.islice(value.items(), limit_of("fields")):
            _pairs(item, f"{prefix}.{key}" if prefix else str(key), depth+1, out)
    elif isinstance(value, (list, tuple)) and depth < limit_of("depth") and any(isinstance(v, (Mapping, list, tuple)) for v in value):
        for i, item in enumerate(itertools.islice(value, limit_of("fields"))):
            _pairs(item, f"{prefix}.{i}" if prefix else str(i), depth+1, out)
    elif value is not None and value != "":
        out.append(f"{prefix} is {_value_text(value)}" if prefix else _value_text(value))


def plain(record):
    """The fallback: one plain sentence for a record (`column is value, ...`; a bare row's values joined)."""
    if isinstance(record, Mapping):
        parts = []
        _pairs(record, "", 0, parts)
        text = ", ".join(parts)
    elif isinstance(record, (list, tuple)):
        text = store.FIELD_SEP.join(_value_text(v) for v in itertools.islice(record, limit_of("fields")) if v is not None)
    else:
        text = _value_text(record)
    return Statement(text=_cap(_mask(text+"." if text else ""), limit_of("text")))


def templates(entry):
    """The template lines of a mapping: a string, a list of strings, or a dict whose `say` is either."""
    say = entry.get("say") if isinstance(entry, Mapping) else entry
    if say is None:
        return []
    return [say] if isinstance(say, str) else [str(s) for s in say]


def _graph(records, spec, source):
    name_key = spec.get("name") if isinstance(spec, Mapping) else None
    out = []
    def props(found, skip):
        return {k: _value_text(v) for k, v in itertools.islice(((k, v) for k, v in (found or {}).items()
                                                                 if k != skip and v not in (None, "")), limit_of("roles"))}
    for result in records:
        result = result.get("graph", result) if isinstance(result, Mapping) else {}
        if not isinstance(result, Mapping):
            continue
        names = {}
        for node in itertools.islice(result.get("nodes") or [], limit_of("records")):
            found = node.get("properties") or {}
            key = name_key or "name"
            name = found.get(key) if found.get(key) not in (None, "") else node.get("id")
            names[node.get("id")] = _value_text(name)
            for label in node.get("labels") or []:
                out.append(Statement(text="", subj=names[node.get("id")], rel="is_a", obj=_value_text(label).casefold(),
                                     from_=source, extra=props(found, key)))
        for edge in itertools.islice(result.get("relationships") or [], limit_of("records")):
            start = edge.get("startNode", edge.get("start"))
            end = edge.get("endNode", edge.get("end"))
            rel = _identifier(str(edge.get("type") or ""))
            if rel and start is not None and end is not None:
                out.append(Statement(text="", subj=names.get(start, _value_text(start)), rel=rel,
                                     obj=names.get(end, _value_text(end)), from_=source,
                                     extra=props(edge.get("properties"), None)))
    out = out[:limit_of("statements")]
    for st in out:
        st.text = _cap(_mask(narrate(st)), limit_of("text"))
    return out


@functools.lru_cache(maxsize=512)
def _parsed(lines):
    """The parsed templates of a mapping (never changed by a narrator: statements are copies)."""
    return tuple(parse(t) for t in lines)


@functools.lru_cache(maxsize=512)
def _regex(pattern):
    return re.compile(pattern)


def _matched(record, mapping):
    """The record with the mapping's `match` groups and `find` arrays added, or None when a `match` fails (a value is
    read up to the schema's max_match characters)."""
    if not isinstance(record, Mapping):
        return None
    most, out = int(_narr_schema().get("max_match", 4000)), dict(record)
    try:
        for key, pattern in (mapping.get("match") or {}).items():
            value = record.get(key)
            m = None if value is None else _regex(str(pattern)).fullmatch(str(value)[:most])
            if m is None:
                return None
            out.update({k: v for k, v in m.groupdict().items() if v is not None})
        for name, spec in (mapping.get("find") or {}).items():
            value = out.get(spec.get("in")) if isinstance(spec, Mapping) else None
            out[name] = [] if value is None else [m.groupdict() for m in itertools.islice(
                _regex(str(spec.get("re"))).finditer(str(value)[:most]), limit_of("fields"))]
    except (re.error, TypeError, AttributeError):
        return None
    return out


def _prose_records(records, lines):
    """A prose mapping (`prose: true`): each template is a sentence, never read as the compact form; its ${path}s are
    filled (masked, capped values) and the line is kept when every path finds something. A record no template can say
    anything about reads as one plain sentence."""
    out = []
    for record in records:
        if len(out) >= limit_of("statements"):
            break
        before = len(out)
        for line in lines:
            missing = []
            def one(m):
                value = _resolve(m.group(1), record, {}) if isinstance(record, Mapping) else None
                if value is None or value == "":
                    missing.append(m.group(1))
                    return ""
                return _value_text(value)
            text = _PLACEHOLDER.sub(one, _flat(line))
            if not missing and text.strip():
                out.append(Statement(text=_cap(_mask(text), limit_of("text"))))
        if len(out) == before:
            out.append(plain(record))
    return [st for st in out if st.text][:limit_of("statements")]


def _spread(made, roles):
    """Each key of `roles` (a record's mapping) as one more role of the statements just made from it."""
    extra = {}
    for key, value in itertools.islice(roles.items(), limit_of("roles")):
        name, text = _identifier(str(key)), _value_text(value)
        if name and text:
            extra[name] = text
    for st in made:
        if st.formal():
            st.extra = {**st.extra, **{k: v for k, v in extra.items() if k not in st.extra}}
            st.text = _cap(_mask(narrate(st)), limit_of("text"))


def narrate_records(records, mapping):
    """Statements from records (nested dicts and lists, as JSON) through a mapping: template line(s) with paths, a
    dict with `say`, or a graph mapping (`{graph: true|{name: <property>}, from: <source>}`) over nodes and
    relationships. Without a mapping, or for a record no template says anything about, one plain sentence each."""
    if records is None:
        return []
    records = [records] if isinstance(records, Mapping) else list(itertools.islice(records, limit_of("records")))
    if isinstance(mapping, Mapping) and mapping.get("graph"):
        return _graph(records, mapping["graph"], mapping.get("from"))
    if isinstance(mapping, Mapping) and mapping.get("prose"):
        return _prose_records(records, templates(mapping))
    parsed = _parsed(tuple(templates(mapping)))
    picky = isinstance(mapping, Mapping) and (mapping.get("match") or mapping.get("find"))
    spread = mapping.get("roles_from") if isinstance(mapping, Mapping) else None
    out, work = [], [limit_of("statements")*4]   # one budget for the whole call; past it, records read as plain sentences
    for record in records:
        if len(out) >= limit_of("statements"):
            break
        if picky:
            record = _matched(record, mapping)
            if record is None:
                continue
        before = len(out)
        for template in parsed:
            if template.formal():
                _expand(template, record, {}, 0, out, work)
            else:   # a prose template: its paths filled into the text only
                text = _fill(template.text, record, {}, False) if isinstance(record, Mapping) else None
                if text:
                    out.append(Statement(text=_cap(text, limit_of("text"))))
        if spread and isinstance(record, Mapping) and isinstance(record.get(spread), Mapping):
            _spread(out[before:], record[spread])
        if len(out) == before:
            out.append(plain(record))
    return [st for st in out if st.text][:limit_of("statements")]   # a record with nothing to say gives no statement (never an empty one)


def narrate_rows(rows, mapping, context=None):
    """Statements from SQL-like rows (dicts, sqlite3.Row, or sequences named by the mapping's `columns`), with
    `context` (host, job, at, ...) filling paths a row doesn't have. Several templates give several statements per
    row; an unmapped row reads as one plain sentence."""
    columns = mapping.get("columns") if isinstance(mapping, Mapping) else None
    records = []
    for row in itertools.islice(rows or [], limit_of("records")):
        if hasattr(row, "keys"):
            row = {k: row[k] for k in row.keys()}
        elif isinstance(row, (list, tuple)) and columns:
            row = dict(zip(columns, row))
        if context and isinstance(row, dict):
            row = {**context, **row}
        records.append(row)
    return narrate_records(records, mapping)


# The narratives file: loaded, checked, yours or the shipped one ----------------------------------------------------

_SOURCE_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,79}")
_NARR = {"key": None, "at": -1e9, "data": None, "which": None, "refused": []}
_NARR_LOCK = threading.Lock()
_NARR_LOADING = threading.local()   # set while a file is checked: parse() inside the check narrates without the tables


def personal_narratives():
    return lucy_config.data_dir()/"narratives.yaml"


def _narr_schema():
    return lucy_config.base(NARRATIVES_SCHEMA)


def _templates_ok(value, at, schema, formal):
    lines = [value] if isinstance(value, str) else value
    if not isinstance(lines, list) or not lines or not all(isinstance(t, str) and t.strip() for t in lines):
        return [f"{at}: one template or a list of templates"]
    why = [f"{at}: at most {schema['max_templates']} templates"] if len(lines) > schema["max_templates"] else []
    for line in lines:
        if len(line) > MAX_TEXT:
            why.append(f"{at}: a template of at most {MAX_TEXT} characters")
        elif formal and not parse(line).formal():
            why.append(f"{at}: {line[:60]!r} is not in the compact form subject relation object {{role: value}} (a relation that is not a core one needs an underscore or roles)")
    return why


def _regex_ok(pattern, at, schema):
    if not isinstance(pattern, str) or not pattern or len(pattern) > schema["max_regex"]:
        return [f"{at}: a regular expression of 1-{schema['max_regex']} characters"]
    try:
        re.compile(pattern)
    except re.error as exc:
        return [f"{at}: bad regular expression: {exc}"]
    return []


def _value_ok(kind, value, at, schema, spec):
    """Problems with one value of the narratives file against its schema type (config/data/schemas/narratives.yaml)."""
    if kind == "bool":
        if not isinstance(value, bool):
            return [f"{at}: true or false"]
    elif kind == "int":
        if isinstance(value, bool) or not isinstance(value, int) or not spec.get("min", value) <= value <= spec.get("max", value):
            return [f"{at}: a whole number between {spec.get('min')} and {spec.get('max')}"]
    elif kind == "text":
        if not isinstance(value, str) or not value:
            return [f"{at}: text"]
    elif kind == "strlist":
        if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
            return [f"{at}: a list of names"]
    elif kind == "phrases":
        if not isinstance(value, dict) or not all(_VERB.fullmatch(str(k)) and isinstance(v, str) and v.strip() for k, v in value.items()):
            return [f"{at}: relation -> words"]
    elif kind == "verbs":
        if not isinstance(value, dict) or not all(_VERB.fullmatch(str(k)) and isinstance(v, list) and len(v) == 3
                                                  and all(isinstance(w, str) and w.strip() for w in v) for k, v in value.items()):
            return [f"{at}: relation -> [present, past, base]"]
    elif kind == "graph":
        if not (value is True or value is False or isinstance(value, dict) and set(value) <= {"name"}
                and all(isinstance(v, str) for v in value.values())):
            return [f"{at}: true or {{name: <property>}}"]
    elif kind in ("templates", "formal"):
        return _templates_ok(value, at, schema, kind == "formal")
    elif kind == "regexmap":
        if not isinstance(value, dict) or not value:
            return [f"{at}: field -> regular expression"]
        return [w for k, v in value.items() for w in _regex_ok(v, f"{at}.{k}", schema)]
    elif kind == "finds":
        if not isinstance(value, dict) or not value:
            return [f"{at}: name -> {{in: <field>, re: <regex>}}"]
        why = []
        for k, v in value.items():
            if not _VAR.fullmatch(str(k)) or not isinstance(v, dict) or set(v) != {"in", "re"} or not isinstance(v["in"], str):
                why.append(f"{at}.{k}: {{in: <field>, re: <regex>}}")
            else:
                why += _regex_ok(v["re"], f"{at}.{k}.re", schema)
        return why
    elif kind == "rules":
        if not isinstance(value, list) or not value or len(value) > schema["max_rules"]:
            return [f"{at}: a list of 1-{schema['max_rules']} rules"]
        return [w for i, rule in enumerate(value) for w in _keys_ok(rule, schema["rule"], f"{at}[{i+1}]", schema)]
    elif kind == "sources":
        if not isinstance(value, dict):
            return [f"{at}: source name -> mapping"]
        why = []
        for name, entry in value.items():
            if not _SOURCE_NAME.fullmatch(str(name)):
                why.append(f"{at}: bad source name {str(name)[:40]!r}")
            elif isinstance(entry, (str, list)):
                why += _templates_ok(entry, f"{name}", schema, False)
            else:
                why += _keys_ok(entry, schema["source"], str(name), schema)
        return why
    else:
        return [f"{at}: unknown type {kind!r} in the schema"]
    return []


_VAR = re.compile(r"[A-Za-z_]\w{0,39}")


def _keys_ok(entry, keys, at, schema):
    if not isinstance(entry, dict):
        return [f"{at}: a mapping"]
    why = [f"{at}: unknown key {str(k)[:40]!r}" for k in entry if k not in keys]
    why += [f"{at}: {k} is required" for k, spec in keys.items() if spec.get("required") and k not in entry]
    for key, value in entry.items():
        if key in keys:
            why += _value_ok(keys[key]["type"], value, f"{at}.{key}" if at else key, schema, keys[key])
    return why


def check_narratives(text):
    """(data, problems) for the text of a narratives file: YAML, size and the schema (config/data/schemas/
    narratives.yaml): known keys and types, regular expressions that compile, perceive templates in the compact form."""
    import yaml
    schema = _narr_schema()
    if not isinstance(text, str) or len(text.encode("utf-8", "replace")) > schema["max_bytes"]:
        return None, [f"narratives are YAML text of at most {schema['max_bytes']} bytes"]
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        return None, ["YAML error: " + " ".join(str(exc).split())[:200]]
    flag = getattr(_NARR_LOADING, "on", False)
    _NARR_LOADING.on = True
    try:
        why = _keys_ok(data, schema["top"], "", schema)
    finally:
        _NARR_LOADING.on = flag
    return (data if not why else None), why


def _read_text(path):
    try:
        return path.read_text(encoding="utf-8") if not path.is_symlink() else None
    except (OSError, UnicodeError):
        return None


def _file_stamp(path):
    try:
        st = os.stat(path)
        return (str(path), st.st_mtime_ns, st.st_size, st.st_ino)
    except OSError:
        return (str(path), None)


SHIPPED_FALLBACK = ("attention.", "context.", "digest.", "bus.mind.steer")   # sources a personal copy may lack (newer
# than the copy): each missing one is read from the shipped file, so the views never show a blank sentence


def _with_shipped(data, shipped):
    """data with each SHIPPED_FALLBACK source it lacks taken from the shipped narratives (one log line naming them)."""
    text = _read_text(shipped)
    got = check_narratives(text)[0] if text is not None else None
    mine = data.get("sources") or {}
    missing = {k: v for k, v in ((got or {}).get("sources") or {}).items()
               if k.startswith(SHIPPED_FALLBACK) and k not in mine}
    if not missing:
        return data
    lucy_config.warn(f"narratives: yours lacks {len(missing)} newer sentences ({', '.join(sorted(missing)[:4])}"
                     f"{', …' if len(missing) > 4 else ''}); using the shipped ones")
    return {**data, "sources": {**mine, **missing}}


def narratives_loaded(fresh=False):
    """(the effective narratives, "yours" | "shipped" | "none", [why yours or the shipped file was refused]). Re-read at
    most once a second, and only when a file changed. While a file is being checked: ({}, "none", [])."""
    if getattr(_NARR_LOADING, "on", False):
        return {}, "none", []
    now = time.monotonic()
    hit = _NARR
    if not fresh and hit["data"] is not None and now-hit["at"] < 1.0:
        return hit["data"], hit["which"], hit["refused"]
    with _NARR_LOCK:
        mine, shipped = personal_narratives(), lucy_config.ROOT/NARRATIVES
        key = (_file_stamp(mine), _file_stamp(shipped))
        if not fresh and _NARR["data"] is not None and _NARR["key"] == key:
            _NARR["at"] = now
            return _NARR["data"], _NARR["which"], _NARR["refused"]
        data, which, refused = {}, "none", []
        for name, path in (("yours", mine), ("shipped", shipped)):
            if key[0 if name == "yours" else 1][1] is None:
                continue
            text = _read_text(path)
            got, why = check_narratives(text) if text is not None else (None, ["unreadable (or a link)"])
            if got is not None:
                data, which = got, name
                break
            refused += [f"{name}: {w}" for w in why]
        if which == "yours":   # a personal copy from before a source was shipped: that source falls back to the shipped one
            data = _with_shipped(data, shipped)
        if refused and refused != _NARR["refused"]:
            lucy_config.warn("narratives refused (" + "; ".join(refused[:4]) + ")" +
                             (f"; using the {which} file" if which != "none" else "; plain narratives only"))
        _NARR.update(key=key, at=now, data=data, which=which, refused=refused)
        return data, which, refused


def narratives_status():
    """{which: yours | shipped | none, refused: [reasons]} for the views and Lucy."""
    _, which, refused = narratives_loaded(fresh=True)
    return {"which": which, "refused": list(refused)}


def narratives_text():
    """The effective narratives text (yours when valid, else the shipped file), for editing as file target TARGET."""
    _, which, _ = narratives_loaded(fresh=True)
    path = personal_narratives() if which == "yours" else lucy_config.ROOT/NARRATIVES
    return _read_text(path) or ""


def check_narratives_text(text):
    """Raise ValueError with every reason unless text may be saved as your narratives. Writes nothing."""
    _, why = check_narratives(text)
    if why:
        raise ValueError("narratives refused: " + "; ".join(why[:6]) + (f" (+{len(why)-6} more)" if len(why) > 6 else ""))


def narratives(source=None):
    """The narrator mappings (yours when valid, else config/data/narratives.yaml): all of them by source name, or one
    (None when unknown)."""
    sources = narratives_loaded()[0].get("sources") or {}
    return sources if source is None else sources.get(source)


def say(source, record) -> str:
    """The generic narrator: the sentence the narratives source `source` (config/data/narratives.yaml, yours when
    valid) says about one record, masked and capped; one plain sentence when the source is unknown or can't fill it.
    The phrasing lives in config, never in the caller."""
    got = narrate_records([record], narratives(source))
    return got[0].text if got else plain(record).text


def _say(source, records, out):
    """Statements of generated records through the narratives source `source`, appended to out (bounded)."""
    room = limit_of("statements")-len(out)
    if room > 0:
        out.extend(narrate_records(records, narratives(source))[:room])


def tool_statements(catalog):
    """The statements describing each catalog tool (design 32 §12), generated from the catalog (llm/tools.py CATALOG:
    name -> Tool(name, purpose, grade, roles, fn)), never hand-written: a record per tool through the narratives source
    `catalog.tool` (`<name> is_a tool {grade, roles, purpose}`) and one per parameter of its function through
    `catalog.parameter` (`<name> needs <parameter> {default}`). They only describe: the grade stays the authority, and
    none of them may act (`from: catalog`)."""
    import inspect
    out = []
    for name, tool in itertools.islice((catalog or {}).items(), limit_of("statements")):
        name = _identifier(str(name))
        if not name:
            continue
        _say("catalog.tool", [{"name": name, "grade": tool.grade, "roles": sorted(tool.roles), "purpose": tool.purpose}], out)
        try:
            params = list(inspect.signature(tool.fn).parameters.values())
        except (TypeError, ValueError):
            params = []
        rows = [{"tool": name, "name": param.name, "default": None if param.default is param.empty else _value_text(param.default)}
                for param in params[:limit_of("roles")] if param.kind not in (param.VAR_POSITIONAL, param.VAR_KEYWORD)]
        if rows:
            _say("catalog.parameter", rows, out)
    return out[:limit_of("statements")]


_BRANCHES = ("then", "else", "do")


def _recipe_steps(steps, name, at, out):
    """The statements of one block of chain steps: each step through `recipe.step.<the first of its keys with a
    narratives source>`, then `recipe.step.follows` (the step before it in the same block); nested blocks after."""
    prev = None
    for i, step in enumerate(steps if isinstance(steps, list) else []):
        if len(out) >= limit_of("statements") or not isinstance(step, dict):
            return
        here = f"{at}.{i+1}" if at else str(i+1)
        record = {"recipe": name, "step": f"step {here}", **{str(k): v for k, v in step.items() if k not in _BRANCHES}}
        kind = next((f"recipe.step.{k}" for k in step if narratives(f"recipe.step.{k}") is not None), None)
        if kind:
            _say(kind, [record], out)
        if prev is not None:
            _say("recipe.step.follows", [{"recipe": name, "step": f"step {here}", "prev": f"step {prev}"}], out)
        prev = here
        for branch in _BRANCHES:
            if isinstance(step.get(branch), list):
                _recipe_steps(step[branch], name, f"{here}.{branch}", out)


def recipe_statements(name, steps, kind, tools=()):
    """A recipe as statements (design 32 §12), generated, never hand-written: its record through the narratives
    source `recipe` (`<name> is_a recipe {kind}`) and one statement per step. kind "context": a context recipe's
    sources (`recipe.source`: `<name> has source <source> {field, k, max_bytes, ...}`); "chain": a chain's steps
    (`recipe.step.*`, nested blocks as `step <n>.then.<m>`); "runbook": the recipe's text, which uses each tool of
    `tools` it names (`recipe.uses`, in the order the text names them). All describe, never act."""
    subj = _identifier(str(name)) if kind == "runbook" else _value_text(name)
    if not subj:
        return []
    out = []
    _say("recipe", [{"name": subj, "kind": kind}], out)
    if kind == "context":
        rows = [{"recipe": subj, "source": entry["source"], "roles": {k: v for k, v in entry.items() if k != "source"}}
                for entry in itertools.islice(steps or [], limit_of("statements")-1) if isinstance(entry, dict) and entry.get("source")]
        if rows:
            _say("recipe.source", rows, out)
    elif kind == "chain":
        _recipe_steps(steps, subj, "", out)
    elif kind == "runbook":
        text = str(steps or "")
        found = sorted((m.start(), t) for t in tools for m in [re.search(rf"(?<![\w]){re.escape(str(t))}(?![\w])", text)] if m)
        if found:
            _say("recipe.uses", [{"recipe": subj, "tool": tool} for _, tool in found[:limit_of("statements")-1]], out)
    return out[:limit_of("statements")]


_FENCE = re.compile(r"^```\s*statements\s*$")
_TERM = r'(?:"[^"\n]{1,200}"|[A-Za-z0-9_][\w.:/@+-]{0,199})'
COMPACT = re.compile(rf"{_TERM} (?:not )?(?:{'|'.join(CORE)}) {_TERM} \{{[^{{}}\n]*\}}")   # a plain line's whole form


def md_statements(text, source, learned=None):
    """The statements a Markdown document carries (design 32 §12): the lines of each ```statements fenced block (the
    fence at the start of a line) and, outside any fence, only lines that are wholly the formal compact form (`subject
    relation object {role: value}`: one-token or quoted terms, a core relation, a role block); everything else stays
    narrative. Each is a `hypothesis` `from: <source>` (doc:<path>), whatever status or source a line claims: a
    document is not evidence that may act (design 33 §F, I2/I3). Lines after the `learned` heading (the runbook's
    Learned recipes, written by a voice) are that voice's hypotheses instead: (heading, voice)."""
    out, fence, inside, voice = [], None, False, None
    for line in str(text or "").splitlines():
        if learned and line.strip() == learned[0]:
            voice = learned[1]
        bare = line.rstrip()
        if fence is None and _FENCE.match(bare):
            fence, inside = "statements", True
            continue
        if bare.startswith("```"):
            fence = None if fence is not None else "other"
            inside = False
            continue
        if fence == "other" or not bare.strip():
            continue
        if not inside and not COMPACT.fullmatch(bare):
            continue
        st = parse(bare.strip())
        if not st.formal():
            continue
        st.from_, st.status = voice or source, "hypothesis"
        st.text = narrate(st)
        out.append(st)
        if len(out) >= limit_of("statements"):
            break
    return out
