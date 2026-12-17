"""Statements across LucyTop (design 32 §5, §6, §12, §15, §16; plan 29 Task 12): one place that reads them where they
already are, never a new store and never a write.

- **Where statements live:** the tool catalog (grammar.tool_statements, generated), the recipes (context recipes,
  approved chains, the runbook's recipes: grammar.recipe_statements), Markdown docs (the lucytop indexer's
  `docs.meta.statements` in knowledge.sqlite3), the state of mind (`edges.roles` in world.sqlite3, with each edge's
  status and validity), memories (`memory_links.roles`, a memory's `hints.statements` in state.sqlite3).
- **find(pattern)** is the read tool `facts(pattern)`: statements matching a role pattern (grammar.match), masked,
  bounded per source (SCAN rows) and in total (limit). Stores are opened read-only and never created.
  A statement from a Stacks page that stacks.cloud_ok refuses (its doc, an edge's source or ends, a from field naming
  stack:<path>), or from a local-only memory, is never read here (stacks.cloud_ok, the one boundary): facts reach the
  cloud voices.
- **Facts** answers the chain grammar operators (kind_of, part_of: bounded closure over `is_a`/`part_of` and `same_as`,
  at most HOPS hops; has; possession `x's attr`; about) only from statements that may act (grammar.may_act: a fact or
  confirmed statement from the collector, an index or the owner), and only on resolved terms: a value that is not the
  subject of any such statement (by entity id or label) matches nothing; it is never forced onto an entity. `about` is
  recall's (meaning when the librarian runs, keywords otherwise). Context `in` and tense `was`/`is` narrow them: `is`
  is what holds now (an open edge, not told in the past), `was` what held before (a closed edge, or told as `was`).
- **held(mind)** is the state of mind's `held` provider (design 32 §16): the open hypotheses an open Decision, an
  approved chain or an open task (a plan) refers to, by both endpoint ids, both endpoint labels or the statement
  itself; they are exempt from the uncertain-belief cap. When the references can't be read, every open hypothesis is
  held (the cap then retires nothing)."""
import json
import re
import sqlite3

import lucytop.core.config as lucy_config
import lucytop.storage.db as lucy_db
import lucytop.knowledge.grammar as lucy_grammar
import lucytop.knowledge.stacks as lucy_stacks
import lucytop.plane.store as lucy_store

SOURCES = ("tools", "recipes", "docs", "mind", "memories")
# Defaults of the settings knowledge.facts.<name> (read where used, _n):
HOPS = 6           # hops: kind_of / part_of closure (design 32 §5, design 33 §7.2)
SCAN = 5000        # scan: rows read per source per query
LIMIT = 200        # limit: statements find() returns at most
MAX_KEYS = 20      # max_keys: roles in a pattern
MAX_VALUE = 200    # max_value: characters of a pattern value
MAX_ANY = 20       # max_any: values in a pattern list ("any of")
WAIT = 0.5         # wait: seconds a read-only open waits on a busy store
REFS = 500         # refs: open Decisions, approved chains and open tasks held() reads, each
REF_CHARS = 20000  # ref_chars: characters of each one it reads
VISITED = 2000     # visited: terms one closure visits at most
_DEFAULTS = {"hops": HOPS, "scan": SCAN, "limit": LIMIT, "max_keys": MAX_KEYS, "max_value": MAX_VALUE, "max_any": MAX_ANY,
             "wait": WAIT, "refs": REFS, "ref_chars": REF_CHARS, "visited": VISITED}


def _n(name):
    return lucy_config.number(f"knowledge.facts.{name}", _DEFAULTS[name])


_KEY = re.compile(r"[A-Za-z_]\w{0,39}")


def _cf(value):
    return str(value or "").casefold()


def mask(text):
    return lucy_store.mask_text(str(text))[0]


# Patterns -----------------------------------------------------------------------------------------------------------

def _value(v):
    if isinstance(v, str):
        v = v.strip()
        if not v or len(v) > _n("max_value"):
            raise ValueError(f"a pattern value is 1-{_n('max_value')} characters")
        return {"true": True, "false": False}.get(v.casefold(), v)
    if isinstance(v, bool) or v is None or isinstance(v, (int, float)):
        return v
    raise ValueError("a pattern value is text, a number, true/false or a list of them")


def pattern(text) -> dict:
    """A role pattern from `{rel: acts_on, obj: service}` (the compact form's roles) or a JSON object; a JSON list as a
    value means any of them. ValueError when it is not one."""
    text = str(text or "").strip()
    if not text.startswith("{") or not text.endswith("}"):
        raise ValueError("a pattern is {role: value, ...}, e.g. {rel: is_a, obj: tool}")
    try:
        got = json.loads(text)
    except ValueError:
        got = {}
        for part in lucy_grammar._ROLE_SPLIT.split(text[1:-1].strip()):
            m = lucy_grammar._ROLE.fullmatch(part.strip())
            if not m:
                raise ValueError(f"not a role: {part.strip()[:40]!r}") from None
            got[m.group(1)] = m.group(2)
    if not isinstance(got, dict) or not got or len(got) > _n("max_keys"):
        raise ValueError(f"a pattern names 1-{_n('max_keys')} roles")
    out = {}
    for key, v in got.items():
        if not isinstance(key, str) or not _KEY.fullmatch(key):
            raise ValueError(f"not a role name: {str(key)[:40]!r}")
        if isinstance(v, list):
            if not v or len(v) > _n("max_any"):
                raise ValueError(f"a list of 1-{_n('max_any')} values")
            out[key] = [_value(x) for x in v]
        else:
            out[key] = _value(v)
    return out


# Read-only stores ---------------------------------------------------------------------------------------------------

def _paths():
    import lucytop.knowledge.library as lucy_library
    import lucytop.knowledge.mind as lucy_mind
    return {"docs": lucy_library.path(), "mind": lucy_mind.path(), "state": lucy_store.path()}


PROFILE = {"knowledge.sqlite3": "knowledge", "world.sqlite3": "mind"}


def _open(path):
    """A read-only connection to an existing store, or None (never created)."""
    if not path.is_file() or path.is_symlink():
        return None
    try:
        return lucy_db.connect(path, PROFILE.get(path.name, "state"), "ro", _n("wait"), check_same_thread=False)
    except sqlite3.Error:
        return None


def _rows(db, sql, args=()):
    if db is None:
        return []
    try:
        return db.execute(sql, args).fetchall()
    except sqlite3.Error:   # a store from before the table or column: nothing there
        return []


def _catalog():
    import lucytop.llm.tools as lucy_tools
    import lucytop.plane.toolhost as lucy_toolhost
    return {**lucy_tools.CATALOG, **lucy_toolhost.entries()}   # the owner's approved folder tools too


# Where statements are -----------------------------------------------------------------------------------------------
# Each source yields (statement, (subject id, object id) or None, closed): ids are the mind's node ids, closed is True
# for what no longer holds (an edge the collector no longer sees).

def tool_statements():
    return lucy_grammar.tool_statements(_catalog())


def recipe_statements(state=None):
    """The recipes as statements: every context recipe, every approved chain (state.sqlite3 documents), every recipe
    of the operating book (config/lucy_runbook.md, `### <title>` sections)."""
    import lucytop.llm.recipes as lucy_recipes
    out = []
    for name, r in ((lucy_config.load(lucy_recipes.FILE) or {}).get("recipes") or {}).items():
        if isinstance(r, dict):
            out += lucy_grammar.recipe_statements(name, r.get("sources") or [], "context")
    if state is not None:
        import lucytop.llm.chains as lucy_chains
        for (text,) in _rows(state, "SELECT text FROM documents WHERE kind='chain' ORDER BY ref LIMIT ?", (_n("refs"),)):
            try:
                c = lucy_chains.load(text)
            except ValueError:
                continue
            out += lucy_grammar.recipe_statements(c.name, c.steps, "chain")
    try:
        book = (lucy_config.ROOT/lucy_config.get("claude.lucy.runbook")).read_text(encoding="utf-8")
    except OSError:
        book = ""
    names = tuple(_catalog())
    for part in re.split(r"(?m)^(?=### )", book)[1:_n("refs")+1]:
        title, _, body = part[4:].partition("\n")
        out += lucy_grammar.recipe_statements(title.strip(), body, "runbook", tools=names)
    return out


def _docs(db):
    for id, kind, ref, meta in _rows(db, "SELECT id, kind, ref, meta FROM docs WHERE meta LIKE '%\"statements\"%' "
                                         "ORDER BY id LIMIT ?", (_n("scan"),)):
        try:
            got = json.loads(meta) or {}
            lines = got.get("statements") or []
        except (ValueError, AttributeError):
            continue
        if not lucy_stacks.cloud_ok({"id": id, "kind": kind, "ref": ref, "meta": got}):
            continue   # a doc no cloud model may see (a kept-local page, a local_only doc): its statements neither
        for line in lines[:lucy_grammar.limit_of("statements")]:
            st = lucy_grammar.parse(line)
            if st.formal() and lucy_stacks.cloud_ok({"from": st.from_}):
                yield st, None, False


def _mind(db, rel=None, subj=None, of=None):
    sql = ("SELECT e.src, e.dst, e.roles, e.status, e.valid_to, e.source FROM main.edges e WHERE e.roles IS NOT NULL "
           "AND COALESCE(e.status, '') != 'retired'")
    args = []
    if rel is not None:
        sql, args = sql+" AND COALESCE(e.rel, e.kind)=?", args+[rel]
    if subj is not None:
        sql += " AND (e.src=? OR e.src IN (SELECT id FROM nodes WHERE label=? COLLATE NOCASE))"
        args += [subj, subj]
    if of is not None:
        sql, args = sql+" AND e.roles LIKE ?", args+[f"%of: {of}%"]
    for src, dst, roles, status, valid_to, source in _rows(db, sql+" ORDER BY e.rowid DESC LIMIT ?", args+[_n("scan")]):
        st = lucy_grammar.parse(roles)
        if st.formal() and lucy_stacks.cloud_ok({"source": source, "from": st.from_, "src": src, "dst": dst}):
            st.status = status or st.status
            yield st, (src, dst), valid_to is not None


def _memories(db):
    for roles, ah, asrc, bh, bsrc in _rows(db, "SELECT l.roles, a.hints, a.sources, b.hints, b.sources FROM memory_links l "
                                               "LEFT JOIN memories a ON a.id=l.src LEFT JOIN memories b ON b.id=l.dst WHERE "
                                               "l.roles IS NOT NULL ORDER BY l.rowid DESC LIMIT ?", (_n("scan"),)):
        if not (lucy_stacks.cloud_ok({"hints": ah, "sources": asrc}) and lucy_stacks.cloud_ok({"hints": bh, "sources": bsrc})):
            continue
        st = lucy_grammar.parse(roles)
        if st.formal():
            yield st, None, False
    for hints, sources in _rows(db, "SELECT hints, sources FROM memories WHERE status='active' AND hints LIKE "
                                    "'%\"statements\"%' ORDER BY rowid DESC LIMIT ?", (_n("scan"),)):
        if not lucy_stacks.cloud_ok({"hints": hints, "sources": sources}):
            continue   # a local-only memory's statements stay local
        try:
            got = json.loads(hints) or {}
            lines, auto = got.get("statements") or [], got.get("auto")
        except (ValueError, AttributeError):
            continue
        for line in lines[:lucy_grammar.limit_of("statements")]:
            st = lucy_grammar.parse(line)
            if st.formal():
                if auto:   # an automatic memory (no Decision) only ever holds hypotheses: never may_act
                    st.status, st.from_ = "hypothesis", "auto"
                yield st, None, False


def find(pat, sources=SOURCES, limit=50) -> list:
    """The statements matching a role pattern (grammar.match) from the named sources, masked, at most limit (knowledge.facts.limit)."""
    limit, out, seen = max(1, min(int(limit), _n("limit"))), [], set()
    paths, dbs = _paths(), {}
    try:
        for source in sources:
            if source in ("recipes", "memories"):
                dbs.setdefault("state", _open(paths["state"]))
            elif source in ("docs", "mind"):
                dbs.setdefault(source, _open(paths[source]))
            rel = pat.get("rel") if isinstance(pat.get("rel"), str) else None
            got = {"tools": lambda: ((s, None, False) for s in tool_statements()),
                   "recipes": lambda: ((s, None, False) for s in recipe_statements(dbs.get("state"))),
                   "docs": lambda: _docs(dbs.get("docs")), "mind": lambda: _mind(dbs.get("mind"), rel=rel),
                   "memories": lambda: _memories(dbs.get("state"))}[source]()
            for st, _, _ in got:
                if lucy_grammar.match(st, pat):
                    line = mask(lucy_grammar.render(st))
                    if line not in seen:
                        seen.add(line)
                        out.append(lucy_grammar.parse(line))
                        if len(out) >= limit:
                            return out
    finally:
        for db in dbs.values():
            if db is not None:
                db.close()
    return out


# The chain operators ------------------------------------------------------------------------------------------------

def _holds(st, closed, in_, tense):
    if in_ is not None and _cf(st.in_) != _cf(in_):
        return False
    past = closed or st.tense == "was" or _cf(st.when) == "was"
    return past if tense == "was" else not past and st.tense != "will"


class Facts:
    """One chain run's read-only view of the statements that may act (see the module doc). close() when done."""

    def __init__(self):
        self._dbs, self._docs = {}, None
        self.used = []   # the statements that made an operator hold (a chain step's guard statements, chains.act)

    def _db(self, name):
        if name not in self._dbs:
            self._dbs[name] = _open(_paths()[name])
        return self._dbs[name]

    def close(self):
        for db in self._dbs.values():
            if db is not None:
                db.close()
        self._dbs = {}

    def _doc_facts(self):
        if self._docs is None:
            self._docs = [(st, ids, closed) for st, ids, closed in _docs(self._db("docs")) if lucy_grammar.may_act(st)]
        return self._docs

    def _about(self, rel, term, of=None):
        """The acting statements with relation rel whose subject is term (by label or entity id), or (of) whose
        possessor is term."""
        t = _cf(term)
        for st, ids, closed in self._doc_facts():
            if st.rel == rel and ((of is None and _cf(st.subj) == t) or (of is not None and _cf(st.of) == t)):
                yield st, ids, closed
        mind = self._db("mind")
        rows = _mind(mind, rel=rel, subj=None if of is not None else str(term), of=str(term) if of is not None else None)
        for st, ids, closed in rows:
            if lucy_grammar.may_act(st) and (of is None or _cf(st.of) == t):
                yield st, ids, closed

    @staticmethod
    def _objects(st, ids):
        return {_cf(st.obj)} | ({_cf(ids[1])} if ids else set())

    def relation(self, x, rel, y, in_=None, tense="is") -> bool:
        """An acting statement `x rel y` holds (in_, tense as given)."""
        for st, ids, closed in self._about(rel, x):
            if _holds(st, closed, in_, tense) and _cf(y) in self._objects(st, ids):
                self.used.append(st)
                return True
        return False

    def _closure(self, rel, x, y, in_, tense):
        goal, frontier, via = _cf(y), {str(x)}, {_cf(x): None}   # via: term -> (statement, previous term)

        def path(st, term):
            out = [st]
            while via.get(term) is not None:
                st, term = via[term]
                out.append(st)
            return out[::-1]
        for _ in range(_n("hops")):
            step = set()
            for term in frontier:
                found = [(st, ids, closed, st.obj) for st, ids, closed in self._about(rel, term)]
                found += [(st, ids, closed, st.obj) for st, ids, closed in self._about("same_as", term)]
                found += [(st, None, closed, st.subj) for st, ids, closed in self._same_as_to(term)]   # symmetric
                for st, ids, closed, obj in found:
                    if not _holds(st, closed, in_, tense):
                        continue
                    if goal in {_cf(obj)} | ({_cf(ids[1])} if ids else set()):
                        self.used += path(st, _cf(term))
                        return True
                    for nxt in ({obj} | ({ids[1]} if ids else set())):
                        if nxt and _cf(nxt) not in via and len(via) < _n("visited"):
                            via[_cf(nxt)] = (st, _cf(term))
                            step.add(nxt)
            if not step:
                return False
            frontier = step
        return False

    def _same_as_to(self, term):
        """same_as is symmetric: the acting statements `<a> same_as term`."""
        t = _cf(term)
        for st, ids, closed in self._doc_facts():
            if st.rel == "same_as" and _cf(st.obj) == t:
                yield st, ids, closed

    def kind_of(self, x, y, in_=None, tense="is") -> bool:
        return self._closure("is_a", x, y, in_, tense)

    def part_of(self, x, y, in_=None, tense="is") -> bool:
        return self._closure("part_of", x, y, in_, tense)

    def has(self, x, y, in_=None, tense="is") -> bool:
        return self.relation(x, "has", y, in_, tense)

    def possession(self, x, attr, in_=None, tense="is"):
        """`x's attr`: the value of `x has <attr> <value>`, else of `<attr> <rel> <value> {of: x}`; None when nothing
        says (the first statement found wins)."""
        a = _cf(attr)
        for st, ids, closed in self._about("has", x):
            words = str(st.obj or "").split(" ", 1)
            if _holds(st, closed, in_, tense) and len(words) == 2 and _cf(words[0]) == a:
                self.used.append(st)
                return words[1]
        for st, ids, closed in self._of(x):
            if _holds(st, closed, in_, tense) and _cf(st.subj) == a:
                self.used.append(st)
                return st.obj
        return None

    def _of(self, x):
        t = _cf(x)
        for st, ids, closed in self._doc_facts():
            if _cf(st.of) == t:
                yield st, ids, closed
        for st, ids, closed in _mind(self._db("mind"), of=str(x)):
            if lucy_grammar.may_act(st) and _cf(st.of) == t:
                yield st, ids, closed

    def about(self, x, y) -> bool:
        """x is among what recall finds for y (by id, reference or title): meaning when the librarian runs, keywords
        otherwise. Fuzzy: never the sole guard on a heavy step (chains.validate)."""
        import lucytop.knowledge.recall as lucy_recall
        t = _cf(x)
        try:
            hits = lucy_recall.recall(str(y), k=10)
        except Exception:
            return False
        return bool(t) and any(t in (_cf(h.get("id")), _cf(h.get("ref")), _cf(h.get("title"))) for h in hits or ()
                               if isinstance(h, dict))


# The held provider --------------------------------------------------------------------------------------------------

def _references(state):
    import lucytop.plane.actions as lucy_actions
    import lucytop.plane.tasks as lucy_tasks
    marks = lambda n: ",".join("?"*n)
    texts = [f"{t} {p}" for t, p in state.execute(
        f"SELECT title, payload FROM actions WHERE state IN ({marks(len(lucy_actions.OPEN))}) ORDER BY id DESC LIMIT ?",
        (*lucy_actions.OPEN, _n("refs")))]
    texts += [t for (t,) in state.execute("SELECT text FROM documents WHERE kind='chain' ORDER BY at DESC LIMIT ?", (_n("refs"),))]
    texts += [f"{n} {i}" for n, i in state.execute(
        f"SELECT name, input FROM tasks WHERE state IN ({marks(len(lucy_tasks.OPEN))}) ORDER BY created DESC LIMIT ?",
        (*lucy_tasks.OPEN, _n("refs")))]
    return [_cf(t)[:_n("ref_chars")] for t in texts if t]


def held(mind) -> set:
    """{(src, kind, dst)} of the open hypotheses an open Decision, an approved chain or an open task refers to."""
    rows = mind.db.execute("SELECT e.src, e.kind, e.dst, e.roles, s.label, d.label FROM main.edges e "
                           "LEFT JOIN nodes s ON s.id=e.src LEFT JOIN nodes d ON d.id=e.dst "
                           "WHERE e.status='hypothesis' AND e.valid_to IS NULL").fetchall()
    if not rows:
        return set()
    try:
        texts = _references(mind.state())
    except (sqlite3.Error, OSError, PermissionError):
        return {(r[0], r[1], r[2]) for r in rows}   # fail closed: the cap retires nothing it can't check
    out = set()
    for src, kind, dst, roles, sl, dl in rows:
        keys = [(_cf(src), _cf(dst))] + ([(_cf(sl), _cf(dl))] if sl and dl else [])
        head = _cf(str(roles or "").split(" {", 1)[0])
        if any((head and head in t) or any(a in t and b in t for a, b in keys) for t in texts):
            out.add((src, kind, dst))
    return out


# Outcomes (doc 51 mechanism 11) ---------------------------------------------------------------------------------------

def outcomes(act=None, kind=None, since=None, limit=None) -> list:
    """The outcomes of an act (its name: a tool, chain:<name>, service:<verb>, an action kind, a Lazy command's head) or
    of a kind of act (knowledge/outcomes.py KINDS) since a time, newest first: each with its readings before and after
    (pointers to the collector's history, changes and metrics rows) and the owner's label. Read-only (state.sqlite3
    opened read-only, never created); what habits and learned associations read."""
    import lucytop.knowledge.outcomes as lucy_outcomes
    db = _open(_paths()["state"])
    if db is None:
        return []
    try:
        return lucy_outcomes.read(db, act=act, kind=kind, since=since, limit=limit)
    except sqlite3.Error:
        return []
    finally:
        db.close()
