"""The state of mind (design 26 §4.7, plan 29 Task 10, design 32 §4 and §15): the working memory of Lucy and Luke.

`<data_dir>/world.sqlite3` (WAL, 0600, its folder 0700; knowledge/mind/world.py, with the ideas of mind.sqlite3 read beside it)
holds what the machine shows and how active each thing and idea is:
- `nodes(id, kind, label, ref, created, last_seen, meta)`: `entity` nodes are perceptions of the machine keyed by the
  collector's identity keys (`process:<pid>`, `port:tcp:<n>`, `service:<launchd label>`, `container:<name>`,
  `project:<compose project>`, `image:<name>`, `path:<path>`, `setting:<key>`, `entity:<job>:<row key>` for other
  state rows); `episode:<journal episode>`; `memory:<id>`;
- `edges(src, dst, kind, weight, source, confidence, valid_from, valid_to, created_by, rel, text)`: structural edges
  from collector rows (facts `from` the collector: the latest reading wins), perceived through the `perceive` rules of
  config/data/narratives.yaml (grammar narrate_rows; no job, row shape or relation is named here: structural() and
  perceived() are read from those rules; a job without rules is one `entity:<job>:<row key>` per row), `mentions`
  by rules (ids, never label matching), `predicts` (learned associations, doc 51 mechanism 2: associate()), `similar`
  (the engine's top `mind.similar_k` ≥ `mind.similar`). `valid_to`
  is set only when the collector no longer sees a thing; the closed edge is kept, never deleted (until pruned for the
  cap). There is no belief revision: soft edges fade through pruning, facts through newer readings.
  `rel` and `text` are an edge's statement roles (design 32 §4): an optional relation and its plain narrative face.
  Each edge is a grammar Statement (knowledge/grammar.py, statement()): `text` its narrative face, `roles` its compact
  form (`subj rel obj {of, for, in, not, from, status, conf}`); perceptions are `fact`s `from: collector`, a voice's
  uncertain beliefs `hypothesis` (capped: thought.hypotheses.*, design 32 §16);
- `activation(voice, node, a, t, tag)`: per voice (`lucy`, `luke`), decayed lazily `a·exp(-Δt/τ)` (`mind.tau_minutes`).

ingest(event) turns bus events into perceptions, episodes and mentions and seeds the voices: `lucy` from collector
changes, executions (actions, task runs) and pane C turns; `luke` from the rest of the journal (pane CC turns, the
owner's questions). Learned associations (doc 51 mechanism 2, §5 row 3.3; no co-occurrence window): when B is
surprising (the loop's surprise on its stream) or B's act ends well (an action finished done), each A active before it
(each voice's decayed activation: the trace) predicts B, A -predicts-> B moved toward 1 by
`mind.association_rate` · σ(B) · a(A); an expected B (σ 0) teaches nothing, a bad outcome (rejected, failed) weakens
the links to it. Spreading over them happens at recall time (on_recall: what a recalled node predicts joins the voice's
activation, one hop). tick() spreads each voice's new inputs 2 hops (`mind.hops`) over its top `mind.neighbours` open
edges but the learned ones, damped by fan-out, stopping under `mind.spread_min`, never through `mind.stoplist` nodes.
working_set()/render() give a voice's top `mind.working_set` nodes with a one-line statement and pointers (memory and
concept ids). share() publishes `mind.share {from, to, nodes, reason}`; the receiver injects at `mind.share_gain`, tagged
with the sender (never a confirmation). Stage 4b (plan 35 T4, design 26 §4.7): tick(jumps=True) also lets a voice's
top `mind.jump_nodes` active nodes jump to unlinked nodes the engine finds alike (`mind.jump_k` nearest, cosine at least
`mind.thresholds.fast.jump_similar`); mark_used() turns a used jump into a `similar` edge through ingest (Hebbian).
anticipate() predicts, from the current inputs and the last `mind.trajectory` working sets, what the next turn needs and
keeps the engine's hits for it in `anticipated(voice, ref, score, at, used)`, at most `mind.anticipate` per voice;
anticipation_rate() is the share of predictions used. Doc 51: anticipation is mechanism 13's forecast for a turn (what
the next turn needs), its hit rate the forecast hit rate of turns (signals anticipation_hit); the streams' forecasts
(rhythm and trend) are knowledge/surprise.py's, on the same perception (signals forecast_hits). Hubs (design 37 R5): a node takes no new soft link past
`mind.degree_cap`, one with more open edges passes on (degree_cap / fan-out) ** `mind.hub_damping` when spreading, and
working-set lines read through kind and pair indexes with a LIMIT per branch; the loop ticks on events at most every
`mind.tick_min_seconds` (R6). prune() keeps the file under `mind.max_mb`. Everything stored is masked; no
model is ever called here."""
import json
import math
import os
import re
import sqlite3
import sys
import time
from collections import deque
from pathlib import Path

import lucytop.core.config as lucy_config
import lucytop.storage.db as lucy_db
import lucytop.core.text as lucy_layout
import lucytop.knowledge.grammar as lucy_grammar
import lucytop.knowledge.mind.world as lucy_world
import lucytop.knowledge.stacks as lucy_stacks
import lucytop.plane.store as lucy_store
from lucytop.lazy.baseline import private

FILE = lucy_world.FILE
VOICES = ("lucy", "luke")
LIBRARIAN = "librarian"          # the librarian's own stream (plan 44): a speaker everyone hears, not a voice with activation
STREAM_IDS = (*VOICES, LIBRARIAN)   # every stream (knowledge/monologue.py note): each written only by its own writer
PRUNABLE = "COALESCE(status, '') NOT IN ('hypothesis', 'retired')"   # pruning never deletes hypotheses: the cap retires them
# An owner's set membership (plan 42 T4b, Mind.references): a soft `part_of` fact from the owner, open only while the
# owner door's recorded members hash matches (links() turns it into a hypothesis, or closes it, when it no longer does).
# Its weight fades like any soft edge's, but weight pruning never deletes it: the owner's set holds until the owner
# changes it. Cheaper than re-asserting every membership on each links pass (no writes at all).
OWNER_SET = "NOT (kind='mentions' AND rel='part_of' AND created_by='owner' AND status='fact' AND valid_to IS NULL)"
SOFT = ("predicts", "similar", "mentions", "co_occurs")   # soft statements: their weight fades (mind.edge_half_life_days) and
# they are pruned; co_occurs: the retired co-occurrence links (doc 51 §5 row 3.3), left to fade
KINDS = ("entity", "episode", "memory", "concept", "idea", "page", "term")   # term: a word a statement uses that names nothing known; page: a Stacks page (plan 42 T4a), stack:<path>
FIXED = "stack:"   # the source of an owner fact from a Stacks page's fixed text (Mind.fixed): pinned, hard, never closed by
# a reading; a trusted collector fact that contradicts one opens one deduplicated Decision and changes nothing
FIXED_ROW = f"pinned=1 AND created_by='owner' AND source LIKE '{FIXED}%'"
_PID = re.compile(r"\b(?:pid|PID)\s*[:#]?\s*(\d{1,7})\b")
_PORT = re.compile(r"(?:\bport\s+|(?<=[\w\]*]):)(\d{1,5})\b", re.I)
_PATH = re.compile(r"(?<![\w/~])(~?/[\w.@+-]+(?:/[\w.@+-]+)+)")
_LABEL = re.compile(r"\b((?:com|org|io|net|homebrew|application)\.[\w-]+(?:\.[\w-]+)+)\b")
_KEY = re.compile(r"\b([a-z][a-z0-9_]*(?:\.[a-z0-9_*]+){1,4})\b")
# a metric reading's value naming a running program by its share: "<pct>% <name>" or "<name> <pct>%" (its first field)
_PROGRAM = re.compile(r"(?:\d+(?:\.\d+)?%\s+(?P<a>[A-Za-z][\w.+-]{1,63})|(?P<b>[A-Za-z][\w.+-]{1,63})\s+\d+(?:\.\d+)?%)")
NAMES = 500        # newest known entity names a line's words are matched against (mentions)


def _elide(text, most):
    """At most most characters, ending in "…" when shortened (a label never stops mid-sentence without a mark)."""
    text = " ".join(str(text).split())
    return text if len(text) <= most else text[:most-1].rstrip()+"…"


def setting(key):
    return lucy_config.get("mind."+key)


def threshold(name):
    """A cosine threshold of the mind in the `fast` space (`mind.thresholds.fast.<name>`, the flat `mind.<name>` as
    fallback; design 38 §3.3, plan 35 K-c)."""
    import lucytop.knowledge.memory as lucy_memory
    return lucy_memory.threshold(name, "mind")


def path():
    return lucy_config.data_dir()/FILE


RARE = 0.5   # a changes stream usually this few changes per reading, or fewer: it "rarely" changes


def breach_words(state, stream, value, expected, at=None):
    """A departure in words (doc 51 mechanism 1): a changes stream says what changed (the job's changes rows of the
    reading at, else its newest, readers.change_detail; a gone stream its removed rows) and then how rare that is; any
    other stream names its reading and its usual level."""
    import lucytop.knowledge.ideas as lucy_ideas
    import lucytop.plane.readers as lucy_readers
    kind, _, name = stream.partition(":")
    if kind not in ("changes", "gone"):   # gone: stable rows that vanished (_gone), said by their removed rows
        return lucy_ideas.words("breach", stream=name.replace(":", " ") or kind, value=f"{value:.3g}", usual=f"{expected:.3g}")
    like, host = "removed" if kind == "gone" else "%", lucy_store.local_host()
    when = at if at is not None else (state.execute("SELECT MAX(at) FROM changes WHERE host=? AND job=? AND kind LIKE ?",
                                                    (host, name, like)).fetchone() or (None,))[0]
    rows = state.execute("SELECT kind, label, before, after FROM changes WHERE host=? AND job=? AND kind LIKE ? AND at=? "
                         "LIMIT 3", (host, name, like, when)).fetchall()
    said = []
    for k, label, before, after in rows:
        detail = lucy_readers.change_detail({"kind": k, "before": before, "after": after})
        old, _, new = detail.partition(" -> ")
        said.append(lucy_ideas.words(f"change_{k}", label=label, before=old[:80], after=new[:80], value=detail[:80]))
    what = " and ".join(said) or lucy_ideas.words("change_count", job=name, n=f"{value:.3g}")
    usual = lucy_ideas.words("rarely" if expected <= RARE else "usually", job=name, n=f"{expected:.2g}")
    return lucy_ideas.words("breach_change", what=what, usual=usual)


def _ago(seconds):
    import lucytop.knowledge.mind.talk as lucy_talk
    return lucy_talk.ago(seconds)


def mask(text):
    return lucy_store.mask_text(str(text))[0]


def _rules(job):
    """The narratives sources whose `perceive` rules read a job: (rows source, records source), each or None."""
    rows, recs = (lucy_grammar.narratives(f"collector.{job}{tail}") for tail in ("", ".records"))
    return tuple(src if isinstance(src, dict) and src.get("perceive") else None for src in (rows, recs))


def perceived():
    """The jobs the narratives give perceive rules (config/data/narratives.yaml `collector.<job>[.records]`)."""
    out = []
    for name in lucy_grammar.narratives() or {}:
        job = name.removeprefix("collector.").removesuffix(".records")
        if name.startswith("collector.") and job not in out and any(_rules(job)):
            out.append(job)
    return tuple(out)


def structural():
    """The structural relations: every relation the perceive rules write (`<id> <relation> <id>`, not is_a)."""
    rels = []
    for src in (lucy_grammar.narratives() or {}).values():
        for rule in (src.get("perceive") or []) if isinstance(src, dict) else []:
            for line in lucy_grammar.templates(rule):
                st = lucy_grammar._parsed((line,))[0]
                if st.formal() and st.rel != "is_a" and st.obj and st.rel not in rels:
                    rels.append(st.rel)
    return tuple(rels)


JUMP_K_MAX = 5             # a semantic jump looks at no more than this many nearest neighbours (design 33 §F.5 bound)
MAX_NOTE_STATEMENTS = 10   # formal statements of one note taken into the mind (knowledge/monologue.py keeps no more)
DEFAULT_CONF = 0.5         # a voice's statement without its own conf
FORMATS = ("mermaid", "cypher", "graphml", "json")   # --mind export
# GraphML's XML namespace name: an identifier the format requires, never fetched (spelled in two parts so the knowledge
# package's no-download guard, tests/knowledge/test_embed.py, keeps meaning "no URL is ever used here")
GRAPHML_NS = "".join(("http", "://graphml.graphdrawing.org/xmlns"))
MONOLOGUE = "mind.monologue"   # the old shared monologue's bus topic (before streams; still counted); a voice's focus: focus.<voice>
NOW = "now."                   # mind meta + voice: the voice's current focus (plan 44 T4d, mind.now)
STREAM = "stream"              # a voice's own stream (knowledge/monologue.py note): bus topic stream.<voice>
VIEWS = "views"            # <data_dir>/views: mind.md (the graph) and thoughts.md (the stream), rewritten on events
ROLES = ("of", "for_", "in_", "not_")   # an edge's own statement roles (design 32 §4), beside status and source
TEST = "test"              # a hypothesis's proposed test (plan 35 T8): kept in its statement, never run here (knowledge/hypotest.py)
TEST_CHARS = 300           # longest proposed test kept


def statement(subj, rel, obj, **roles):
    """An edge as a grammar Statement (knowledge/grammar.py, design 32): subject, relation, object and roles (of, for_,
    in_, not_, from_, status, conf). Its narrative face (grammar.narrate) is the edge's text; its compact form
    (grammar.render) the edge's roles column."""
    extra = {TEST: roles.pop(TEST)} if roles.get(TEST) not in (None, "") else {}
    roles.pop(TEST, None)
    st = lucy_grammar.Statement(text="", subj=subj, rel=rel, obj=obj, extra=extra,
                                **{k: v for k, v in roles.items() if v not in (None, "")})
    st.text = lucy_grammar.narrate(lucy_grammar.Statement(text="", subj=subj, rel=rel, obj=obj,
                                                          **{k: v for k, v in roles.items() if k in ROLES and v}))
    return st


def _held(mind):
    import lucytop.knowledge.facts as lucy_facts
    return lucy_facts.held(mind)


def connect(file=None):
    """A connection to world.sqlite3 (made when missing, with the ideas beside it) that the caller closes; the folder must be private."""
    import lucytop.storage.graph as lucy_graph
    file = Path(file) if file else path()
    root = file.parent
    lucy_config.private_folder(root)
    if not lucy_store.private_dir(root) or file.is_symlink():
        raise PermissionError("Expected a private LucyTop data directory for the state of mind")
    private(file)
    with lucy_graph.opened(root):   # the ideas' tables, made when missing
        pass
    busy = lucy_config.number("mind.busy_timeout_ms", 5000)
    db = lucy_db.connect(file, "mind", timeout=busy/1000, isolation_level=None, check_same_thread=False)
    try:
        db.executescript(lucy_world.SCHEMA)
        db.create_function("mind_decay", 3, edge_decay, deterministic=True)
        lucy_world.beside(db, root)
        lucy_world.seed(db)
    except BaseException:
        db.close()
        raise
    private(file)
    return db


def read_only(file=None, wait=0.5):
    """A read-only connection to world.sqlite3, with the ideas beside it, that the caller closes (the hook's context, the
    graph views, exports), or None when there is none yet. It never creates or changes anything."""
    file = Path(file) if file else path()
    if file.is_symlink() or not file.is_file() or not lucy_store.private_dir(file.parent):
        return None
    try:
        db = lucy_db.connect(file, "mind", "ro", wait, check_same_thread=False)
    except sqlite3.Error:
        return None
    try:
        db.execute("PRAGMA query_only=OFF")   # for the two views, which are this connection's own; the files are open read-only
        lucy_world.beside(db, file.parent)
        db.execute("PRAGMA query_only=ON")
        if db.execute("SELECT COUNT(*) FROM main.sqlite_master WHERE name IN ('nodes','edges','activation')").fetchone()[0] == 3:
            db.create_function("mind_decay", 3, edge_decay, deterministic=True)
            return db
    except sqlite3.Error:
        pass
    db.close()
    return None


def edge_decay(weight, seen, now, half_life_days=None):
    """A soft edge's weight now: halved every mind.edge_half_life_days (or half_life_days: a trial replay's value) since
    it was last seen (reinforced)."""
    if weight is None:
        return 0.0
    age = max(0.0, float(now)-float(seen or 0))
    days = setting("edge_half_life_days") if half_life_days is None else half_life_days
    return float(weight)*0.5**(age/(86400*float(days)))


def _step(hebbian):
    """A learning step: True is mind.association_rate (doc 51 mechanism 2), a number is itself."""
    return float(setting("association_rate")) if hebbian is True else max(0.0, float(hebbian))


def decayed(a, t, now, tau_minutes=None):
    """Activation a set at t, decayed to now by mind.tau_minutes (or tau_minutes: a trial replay's value)."""
    tau = setting("tau_minutes") if tau_minutes is None else tau_minutes
    return float(a)*math.exp(-max(0.0, now-float(t))/(60*float(tau)))


class Mind:
    """The state of mind over one world.sqlite3 connection (one owner thread: the librarian's mind loop), reading the
    collector's store and journal through `state` (a state.sqlite3 connection, opened when first needed)."""

    def __init__(self, db=None, state=None, clock=time.time, similar=None, publish=None, held=None):
        self.db = db if db is not None else connect()
        self._state, self.clock, self.similar = state, clock, similar
        self.publish = publish            # (topic, payload) -> id; default lucy_store.publish on the state store
        self.inputs = {v: {} for v in VOICES}   # voice -> {node: gain} injected since the last tick
        self.seen = {}                    # job -> collected_at of the last reading perceived
        self.read = {}                    # job -> (its rules, {row: what it declared}) of the last reading (_perceive)
        self.trajectory = {v: deque(maxlen=max(1, int(setting("trajectory")))) for v in VOICES}   # recent working sets
        self.jumps = {v: {} for v in VOICES}   # voice -> {dst: (src, cosine)}: jumps made, until used or mind.jumps_kept
        # () -> {(src, kind, dst)} an open plan, chain or Decision refers to (exempt from the cap): knowledge/facts.held
        self.held = held or (lambda: _held(self))

    def state(self):
        if self._state is None:
            self._state = lucy_store.open_db()
        return self._state

    def close(self):
        self.db.close()

    # -- writing -----------------------------------------------------------------------------------------------------
    def node(self, id, kind, label, ref=None, now=None, **meta):
        now = self.clock() if now is None else now
        id, label = mask(id), mask(label)
        if id.startswith(lucy_world.IDEA):   # an idea: it is in the graph, or it is nowhere
            return id
        got = self.db.execute("SELECT meta FROM main.nodes WHERE id=?", (id,)).fetchone()
        if got is None:
            self.db.execute("INSERT INTO main.nodes VALUES(?,?,?,?,?,?,?)",
                            (id, kind, label, mask(ref or ""), now, now, json.dumps(lucy_store.mask(meta))))
        else:
            merged = {**json.loads(got[0] or "{}"), **lucy_store.mask(meta)}
            merged.pop("gone", None)
            renamed = self.db.execute("SELECT label FROM main.nodes WHERE id=?", (id,)).fetchone()[0] != label
            self.db.execute("UPDATE main.nodes SET label=?, last_seen=?, meta=? WHERE id=?", (label, now, json.dumps(merged), id))
            if renamed:   # the narrative of its open edges follows the better name (the latest reading wins)
                for rowid, src, dst, kind, rel, roles, by, status, conf in self.db.execute(
                        "SELECT rowid, src, dst, kind, rel, roles, created_by, status, confidence FROM main.edges WHERE "
                        "(src=? OR dst=?) AND valid_to IS NULL", (id, id)).fetchall():
                    old = lucy_grammar.parse(roles or "")
                    st = statement(self.label(src), rel or kind, self.label(dst), from_=by, status=status,
                                   conf=None if conf in (None, 1.0) else round(float(conf), 3),
                                   **({k: getattr(old, k) for k in ROLES} if old.formal() else {}),
                                   **({TEST: old.extra.get(TEST)} if old.formal() else {}))
                    self.db.execute("UPDATE main.edges SET text=?, roles=? WHERE rowid=?",
                                    (mask(st.text), mask(lucy_grammar.render(st)), rowid))
        return id

    def label(self, id):
        row = self.db.execute("SELECT label FROM nodes WHERE id=?", (id,)).fetchone()
        return row[0] if row else id

    def edge(self, src, dst, kind, source, now=None, weight=1.0, confidence=1.0, created_by="collector", rel=None, hebbian=False,
             status=None, test=None, target=1.0, **roles):
        """Open (or strengthen) the edge src -kind-> dst. hebbian (a learning step; True: mind.association_rate): weight
        += step·(target - weight) on an open one, a new one starts at step·target (none for target 0).
        The edge is a statement (design 32): roles of, for_, in_, not_ go with it; what the collector perceives is a
        `fact` `from: collector`. status "hypothesis" (a voice's or the model's uncertain belief, created_by the voice):
        not kept under thought.hypotheses.min_conf, and the cap is checked on write (cap_hypotheses). A `fact` or
        `confirmed` statement from anyone but the collector, an index or the owner (grammar.ACTORS) is refused
        (ValueError, nothing written). The ends are masked like every node id.
        test: a hypothesis's proposed test (plan 35 T8), masked, kept as the statement's `test` role and checked against
        knowledge/hypotest.plan's shape; only a hypothesis carries one (ValueError otherwise). It is never run here: a
        test that would act becomes a Decision when the hypothesis is tested.
        A trusted fact with the ends and kind of an open hypothesis is that hypothesis's evidence: the same statement
        confirms it (grammar.confirm: status confirmed, its source the fact's), the negated one contradicts it (closed,
        kept) and is stored as the fact it is."""
        now = self.clock() if now is None else now
        if set(roles)-set(ROLES):
            raise TypeError(f"unknown statement roles {sorted(set(roles)-set(ROLES))}")
        status = status or ("fact" if created_by == "collector" else None)
        if (rel or kind) in lucy_grammar.HYPOTHESES_ONLY:
            status = "hypothesis"   # an analogy or an example is always a hypothesis, whoever says it (plan 42 T4b)
        if status in ("fact", "confirmed") and lucy_grammar._source(created_by) not in lucy_grammar.ACTORS:
            raise ValueError(f"a {status} comes only from {', '.join(lucy_grammar.ACTORS)}, not {created_by!r}")
        src, dst = mask(src), mask(dst)
        if test not in (None, ""):
            test = self._test(src, dst, kind, rel, status, test, now)
        clip = lambda x: min(1.0, max(0.0, float(x)))   # a cosine can be 1 + float noise: weights and confidences stay in [0, 1]
        weight, confidence = clip(weight), clip(confidence)
        guess = status == "hypothesis"
        if guess and float(confidence) < float(lucy_config.get("thought.hypotheses.min_conf")):
            return False
        fact = status in ("fact", "confirmed")
        row = self.db.execute("SELECT rowid, weight, seen, status, roles, valid_from FROM main.edges WHERE src=? AND dst=? AND "
                              "kind=? AND valid_to IS NULL", (src, dst, kind)).fetchone()
        if row is not None and fact and row[3] in ("fact", "confirmed") and \
                bool(lucy_grammar.parse(row[4] or "").not_) != bool(roles.get("not_")):
            if now < float(row[5] or 0):
                return False   # an older reading never overturns a newer one
            if self.db.execute(f"SELECT 1 FROM main.edges WHERE rowid=? AND {FIXED_ROW}", (row[0],)).fetchone():
                return False   # an owner's fixed truth stays (its contradictions are Decisions, fixed_conflicts)
            self._contradict([row[0]], now)   # the newer negation supersedes it (design 32 §15, design 33 §7.4)
            row = None
        if fact and created_by == "collector" and row is None:   # a new reading against the owner's fixed truths: a
            # Decision, nothing changed (readings already held are checked when the fixed truths are synced: fixed())
            self.fixed_conflicts(src, rel or kind, dst, bool(roles.get("not_")), now)
        if fact and not self._functional(src, dst, kind, rel, roles, now):
            return False
        if row is not None and fact and row[3] == "hypothesis":   # the trusted evidence of an open hypothesis
            if self._evidence(row[0], created_by, status, roles, now):
                return True
            row = None   # contradicted and closed: the fact is stored as itself
        if row is not None:
            if hebbian:   # decayed first, then learned: an old link starts again from what is left of it
                step, w = _step(hebbian), edge_decay(row[1], row[2], now)
                self.db.execute("UPDATE main.edges SET weight=?, seen=? WHERE rowid=?", (min(1.0, max(0.0, w+step*(target-w))), now, row[0]))
            elif kind in SOFT:
                self.db.execute("UPDATE main.edges SET weight=MAX(mind_decay(weight, seen, ?), ?), seen=? WHERE rowid=?",
                                (now, weight, now, row[0]))
            return False
        if hebbian and target <= 0:
            return False   # a bad outcome weakens a link, never opens one
        if kind in SOFT and (self._degree(src) >= int(setting("degree_cap")) or self._degree(dst) >= int(setting("degree_cap"))):
            return False   # a hub's soft links stop at mind.degree_cap (design 37 R5); its old ones still strengthen
        rel = rel or (kind if kind in structural()+("mentions", "similar") else None)
        st = statement(self.label(src), rel or kind, self.label(dst), from_=created_by, status=status,
                       conf=None if confidence == 1.0 else round(float(confidence), 3), test=test, **roles)
        self.db.execute("INSERT INTO main.edges(src, dst, kind, weight, source, confidence, valid_from, valid_to, created_by, rel, "
                        "text, seen, status, roles) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (src, dst, kind, min(1.0, _step(hebbian)*target) if hebbian else weight, source, confidence, now, None,
                         created_by, rel, mask(st.text), now, status, mask(lucy_grammar.render(st))))
        if guess:
            self.cap_hypotheses(now)
        return True

    def _degree(self, node):
        """The node's open soft links, counted up to mind.degree_cap (bounded: never a hub's whole fan-out)."""
        cap, soft = int(setting("degree_cap")), ",".join(f"'{k}'" for k in SOFT)
        return sum(self.db.execute(f"SELECT COUNT(*) FROM (SELECT 1 FROM main.edges WHERE {end}=? AND kind IN ({soft}) AND "
                                   "valid_to IS NULL LIMIT ?)", (node, cap)).fetchone()[0] for end in ("src", "dst"))

    def _test(self, src, dst, kind, rel, status, test, now):
        """A hypothesis's proposed test, masked, one line, braces made parentheses, capped; it must come back unchanged
        from knowledge/hypotest.plan (its shape: a read-only check by name, or a Decision's command). ValueError else."""
        import lucytop.knowledge.hypotest as lucy_hypotest
        if status != "hypothesis":
            raise ValueError("only a hypothesis carries a proposed test")
        text = " ".join(mask(str(test)).replace("{", "(").replace("}", ")").split())[:TEST_CHARS]
        text = text.rstrip(",").strip()
        if not text:
            raise ValueError("an empty proposed test")
        st = statement(src, rel or kind, dst, status=status, test=text)
        got = lucy_hypotest.plan({"src": src, "dst": dst, "kind": kind, "rel": rel, "roles": lucy_grammar.render(st),
                                  "valid_from": now})
        if (got["kind"] == "decision" and got["command"] == text) or \
                (text.casefold() in lucy_hypotest.READ_ONLY and got["read_only"]):   # a core relation is checked by facts
            return text
        raise ValueError(f"a proposed test that does not read back as one: {text!r}")

    def _evidence(self, rowid, by, status, roles, now):
        """A trusted fact on the open hypothesis rowid (same ends and kind): True when it confirmed it (grammar.confirm;
        the row becomes the confirmed statement, its source the fact's); False when it negated it (the hypothesis is
        contradicted and closed, kept)."""
        src, dst, kind, rel, old, conf = self.db.execute("SELECT src, dst, kind, rel, roles, confidence FROM main.edges WHERE rowid=?",
                                                         (rowid,)).fetchone()
        guess = lucy_grammar.parse(old or "")
        h = lucy_grammar.Statement(text="h", subj=src, rel=rel or kind, obj=dst, not_=bool(guess.not_), status="hypothesis")
        e = lucy_grammar.Statement(text="e", subj=src, rel=rel or kind, obj=dst, not_=bool(roles.get("not_")), status=status,
                                   from_=by)
        done = lucy_grammar.confirm(h, e)
        if done.status != "confirmed":
            self._contradict([rowid], now)
            return False
        st = statement(self.label(src), rel or kind, self.label(dst), from_=by, status="confirmed",
                       conf=None if conf in (None, 1.0) else round(float(conf), 3),
                       **{k: getattr(guess, k) for k in ROLES}, test=guess.extra.get(TEST))
        self.db.execute("UPDATE main.edges SET status='confirmed', created_by=?, seen=?, text=?, roles=? WHERE rowid=?",
                        (by, now, mask(st.text), mask(lucy_grammar.render(st)), rowid))
        return True

    def _contradict(self, rowids, now):
        """Older facts a newer one contradicts: status contradicted and closed (valid_to), kept, never deleted. An owner's
        fixed truth (FIXED_ROW) is never closed here."""
        rowids = [r for r in rowids if not self.db.execute(f"SELECT 1 FROM main.edges WHERE rowid=? AND {FIXED_ROW}", (r,)).fetchone()]
        self.db.executemany("UPDATE main.edges SET status='contradicted', valid_to=MAX(?, valid_from) WHERE rowid=?",
                            [(now, r) for r in rowids])

    def _functional(self, src, dst, kind, rel, roles, now):
        """A relation in thought.functional holds one value at a time per subject (and place, `in`): a newer fact with
        another object contradicts the open ones (design 33 §7.4). False when one of them is newer than this fact
        (an older reading never overturns a newer one)."""
        if (rel or kind) not in set(lucy_config.get("thought.functional") or []):
            return True
        place = mask(roles.get("in_")) if roles.get("in_") else None
        old = [(r[0], float(r[2] or 0)) for r in self.db.execute(
            "SELECT rowid, roles, valid_from FROM main.edges WHERE src=? AND kind=? AND dst!=? AND valid_to IS NULL AND "
            "status IN ('fact', 'confirmed')", (src, kind, dst)).fetchall() if lucy_grammar.parse(r[1] or "").in_ == place]
        if any(at > now for _, at in old):
            return False
        self._contradict([r for r, _ in old], now)
        return True

    def models(self, pages, now=None):
        """The statements of hypotheses-only pages (stacks.hypothesis_kinds, models/: {page doc id: (compact lines,
        author)}) as the author's hypotheses (never may_act), source the page id, so hypotest can confirm or contradict
        them (signals.model_mismatch). Bounded by the grammar's statements limit per page. One the testing already
        resolved is never opened again (its verdict counts once); one the page no longer says is closed (kept).
        Returns how many are open."""
        now = self.clock() if now is None else now
        conf, held = lucy_config.number("mind.default_conf", DEFAULT_CONF), 0
        with self.db:
            for page, (lines, by) in pages.items():
                source, keep = mask(page), set()
                for line in lines[:lucy_grammar.limit_of("statements")]:
                    st = lucy_grammar.parse(line)
                    if not (st.formal() and st.obj):
                        continue
                    src, dst = self._term(st.subj, now), self._term(st.obj, now)
                    if self.db.execute("SELECT 1 FROM main.edges WHERE src=? AND dst=? AND kind='statement' AND source=? AND "
                                       "status IN ('confirmed', 'contradicted') LIMIT 1", (src, dst, source)).fetchone():
                        continue
                    self.edge(src, dst, "statement", source, now, confidence=conf, created_by=by, rel=st.rel,
                              status="hypothesis", of=st.of, for_=st.for_, in_=st.in_, not_=bool(st.not_))
                    got = self.db.execute("SELECT rowid FROM main.edges WHERE src=? AND dst=? AND kind='statement' AND source=? "
                                          "AND status='hypothesis' AND valid_to IS NULL", (src, dst, source)).fetchone()
                    if got:
                        keep.add(got[0])
                gone = [r[0] for r in self.db.execute("SELECT rowid FROM main.edges WHERE source=? AND status='hypothesis' AND "
                                                      "valid_to IS NULL", (source,)) if r[0] not in keep]
                self.db.executemany("UPDATE main.edges SET valid_to=MAX(?, valid_from) WHERE rowid=?", [(now, r) for r in gone])
                held += len(keep)
        return held

    def fixed(self, pages, now=None):
        """The owner facts of the Stacks pages' fixed text ({page doc id: [compact statement lines]}, from the library)
        as hard statements: kind `statement`, status fact, created_by owner, source the page (FIXED+path), pinned (no
        decay: not a soft kind; never pruned or closed by a reading). A page's facts no longer listed are closed (kept).
        Each is checked against the open collector facts (fixed_conflicts). Returns how many are held."""
        now = self.clock() if now is None else now
        held = 0
        with self.db:
            for page, lines in pages.items():
                source, keep = mask(page), set()
                for line in lines[:lucy_grammar.limit_of("statements")]:
                    st = lucy_grammar.parse(line)
                    if not (st.formal() and st.obj and lucy_grammar.may_act(st) and lucy_grammar._source(st.from_) == "owner"):
                        continue
                    src, dst = self._term(st.subj, now), self._term(st.obj, now)
                    for r, roles in self.db.execute("SELECT rowid, roles FROM main.edges WHERE src=? AND dst=? AND kind='statement' "
                                                    "AND source=? AND valid_to IS NULL", (src, dst, source)).fetchall():
                        if bool(lucy_grammar.parse(roles or "").not_) != bool(st.not_):   # the owner turned it around
                            self.db.execute("UPDATE main.edges SET valid_to=MAX(?, valid_from) WHERE rowid=?", (now, r))
                    self.edge(src, dst, "statement", source, now, created_by="owner", rel=st.rel, status="fact",
                              of=st.of, for_=st.for_, in_=st.in_, not_=bool(st.not_))
                    got = self.db.execute("SELECT rowid FROM main.edges WHERE src=? AND dst=? AND kind='statement' AND valid_to IS "
                                          "NULL AND created_by='owner' AND status IN ('fact', 'confirmed') AND source=?",
                                          (src, dst, source)).fetchone()
                    if got is None:
                        continue   # held already as another owner statement (not this page's): never taken over
                    self.db.execute("UPDATE main.edges SET pinned=1 WHERE rowid=?", (got[0],))
                    keep.add(got[0])
                    held += 1
                    for orow in self.db.execute("SELECT dst, roles FROM main.edges WHERE src=? AND COALESCE(rel, kind)=? AND "
                                                "created_by='collector' AND status='fact' AND valid_to IS NULL",
                                                (src, st.rel)).fetchall():
                        self.fixed_conflicts(src, st.rel, orow[0], bool(lucy_grammar.parse(orow[1] or "").not_), now)
                gone = [r[0] for r in self.db.execute("SELECT rowid FROM main.edges WHERE source=? AND created_by='owner' AND "
                                                      "pinned=1 AND valid_to IS NULL", (source,)) if r[0] not in keep]
                self.db.executemany("UPDATE main.edges SET valid_to=MAX(?, valid_from) WHERE rowid=?", [(now, r) for r in gone])
            listed = [mask(p) for p in pages]
            stale = self.db.execute(f"SELECT rowid, source FROM main.edges WHERE {FIXED_ROW} AND valid_to IS NULL").fetchall()
            self.db.executemany("UPDATE main.edges SET valid_to=MAX(?, valid_from) WHERE rowid=?",
                                [(now, r) for r, src in stale if src not in listed])   # a page gone or no longer fixed
        return held

    def fixed_conflicts(self, src, rel, dst, negated, now=None):
        """A trusted reading `src rel dst` (negated: `not`) against the owner's open fixed truths on src and rel: the same
        object with the other polarity, or (a relation in thought.functional) another object, contradicts one. Nothing
        changes; each contradiction opens ONE `memory` Decision (deduplicated by fixed truth and reading, whatever its
        state) for the owner ("fixed truth X vs observed Y"). Returns the Decision ids."""
        rows = self.db.execute(f"SELECT dst, roles, source, text FROM main.edges WHERE src=? AND kind='statement' AND rel=? AND "
                               f"{FIXED_ROW} AND valid_to IS NULL", (src, rel)).fetchall()
        functional = rel in set(lucy_config.get("thought.functional") or [])
        out = []
        for fdst, roles, source, text in rows:
            told = bool(lucy_grammar.parse(roles or "").not_)
            if not ((fdst == dst and told != negated) or (fdst != dst and functional and not told and not negated)):
                continue
            seen = statement(self.label(src), rel, self.label(dst), from_="collector", status="fact", not_=negated)
            key = mask(f"{roles} | {lucy_grammar.render(seen)}")[:500]
            out.append(self._fixed_decision(key, text or roles, seen.text, source))
        return out

    def _fixed_decision(self, key, fixed, seen, source):
        import lucytop.plane.actions as lucy_actions
        state = self.state()
        got = state.execute("SELECT id FROM actions WHERE source='librarian' AND kind='memory' AND "
                            "json_extract(payload, '$.fixed')=? ORDER BY id LIMIT 1", (key,)).fetchone()
        if got:
            return got[0]
        text = mask(f"Fixed truth in {source.removeprefix(FIXED)}: {fixed} — observed: {seen}")[:400]
        local = not lucy_stacks.cloud_ok({"source": source})   # a kept-local page: its title names nothing (decisions())
        title = "fixed truth vs observed (a local-only page: see Control)" if local else f"fixed truth vs observed: {fixed}"
        return lucy_actions.propose(state, "memory", mask(title)[:120], "safe", "librarian",
                                    {"text": text, "form": "episode", "fixed": key, "page": source, "sources": [source],
                                     **({"local_only": True} if local else {}),
                                     "why": "the machine contradicts one of your fixed truths; nothing was changed: approve to "
                                            "remember the conflict, then edit the page if the truth changed"})

    def pin(self, src, dst, kind, on=True):
        """Pin (or unpin) the open edge src -kind-> dst: a pinned hypothesis is never retired by the cap."""
        self.db.execute("UPDATE main.edges SET pinned=? WHERE src=? AND dst=? AND kind=? AND valid_to IS NULL",
                        (1 if on else 0, mask(src), mask(dst), kind))

    # -- the uncertain-belief cap (design 32 §16) ----------------------------------------------------------------------
    def cap_hypotheses(self, now=None):
        """Retire open hypotheses under thought.hypotheses.min_conf, then the weakest (confidence × decayed strength,
        oldest first) while a voice is over thought.hypotheses.max_per_voice or all are over thought.hypotheses.max.
        Retired: status "retired" and closed (valid_to), so out of recall and the mind, kept in history, never deleted.
        Pinned ones and those self.held() names are exempt. Checked on write; dreaming calls it too. Returns how many."""
        now = self.clock() if now is None else now
        cap, per_voice = int(lucy_config.get("thought.hypotheses.max")), int(lucy_config.get("thought.hypotheses.max_per_voice"))
        least = float(lucy_config.get("thought.hypotheses.min_conf"))
        held = {tuple(h) for h in (self.held() or ())}
        rows = self.db.execute("SELECT rowid, src, kind, dst, created_by, confidence, weight, seen, valid_from, pinned "
                               "FROM main.edges WHERE status='hypothesis' AND valid_to IS NULL").fetchall()
        count, voices = len(rows), {}
        for r in rows:
            voices[r[4]] = voices.get(r[4], 0)+1
        weakest = sorted((r for r in rows if not r[9] and (r[1], r[2], r[3]) not in held),
                         key=lambda r: (float(r[5] or 0)*(edge_decay(r[6], r[7], now) if r[2] in SOFT else float(r[6] or 0)), r[8]))
        retire = [r for r in weakest if float(r[5] or 0) < least]
        for r in retire:
            count, voices[r[4]] = count-1, voices[r[4]]-1
        for r in weakest:
            if r in retire:
                continue
            if (r[4] in VOICES and voices[r[4]] > per_voice) or count > cap:
                retire.append(r)
                count, voices[r[4]] = count-1, voices[r[4]]-1
        if retire:
            self.db.executemany("UPDATE main.edges SET status='retired', valid_to=? WHERE rowid=?", [(now, r[0]) for r in retire])
        return len(retire)

    def hypotheses(self):
        """For the Knowledge row (Task 13): open hypotheses against the cap and how many were retired."""
        per = dict(self.db.execute("SELECT created_by, COUNT(*) FROM main.edges WHERE status='hypothesis' AND valid_to IS NULL "
                                   "AND created_by IN (?, ?) GROUP BY created_by", VOICES).fetchall())
        return {"count": self.db.execute("SELECT COUNT(*) FROM main.edges WHERE status='hypothesis' AND valid_to IS NULL").fetchone()[0],
                "max": int(lucy_config.get("thought.hypotheses.max")), "per_voice": {v: per.get(v, 0) for v in VOICES},
                "max_per_voice": int(lucy_config.get("thought.hypotheses.max_per_voice")),
                "retired": self.db.execute("SELECT COUNT(*) FROM main.edges WHERE status='retired'").fetchone()[0]}

    # -- perceptions -------------------------------------------------------------------------------------------------
    def _rows(self, job):
        row = self.state().execute("SELECT collected_at, rows, extra FROM latest WHERE host=? AND job=?",
                                   (lucy_store.local_host(), job)).fetchone()
        if row is None:
            return None, None
        try:
            return row[0], lucy_store.decode(row[1], row[2])
        except (ValueError, KeyError, TypeError):
            return row[0], None

    def perceive(self, job, rows, at):
        """Write the entities and structural edges one reading shows; close (valid_to) the edges and mark the nodes of
        this job that it no longer shows. Returns (appeared node ids, gone node ids)."""
        found, edges = {}, set()

        def thing(id, label, ref=None, weak=False, **meta):
            if id in found:   # the same thing in several rows: a weak label never replaces a known one; merge what is known
                old_label, old_ref, old_meta = found[id]
                label = old_label if weak else label
                ref, meta = ref or old_ref, {**old_meta, **meta}
            found[id] = (label, ref, meta)
            return id
        if not self._perceive(job, rows, thing, edges):   # a job without perceive rules: one entity per row
            whole = [str(p) for p in ((lucy_config.get("history.volatile") or {}).get(job) or []) if "|" not in str(p)]
            import fnmatch
            for key, row in zip(lucy_store.row_keys(rows), rows):
                if str(row[0]) in ("No visible entries",) or any(fnmatch.fnmatchcase(str(row[0]), p) for p in whole):
                    continue
                thing(f"entity:{job}:{key}", key, type="row")
        if job in (lucy_config.get("collector.metric") or ()):   # doc 51 mechanism 2: a program a reading names is a thing
            for row in rows:
                got = _PROGRAM.fullmatch(str(row[1] if len(row) > 1 else "").split(" · ")[0].strip())
                if got:
                    name = got["a"] or got["b"]
                    thing(f"program:{name}", name, type="program", name=name)
        source = f"collector:{job}"
        appeared = []
        with self.db:
            before = {r[0]: json.loads(r[1] or "{}") for r in self.db.execute(
                "SELECT id, meta FROM main.nodes WHERE json_extract(meta,'$.gone') IS NULL AND EXISTS "
                "(SELECT 1 FROM json_each(main.nodes.meta, '$.jobs') WHERE value=?)", (job,))}
            for id, (label, ref, meta) in found.items():
                got = self.db.execute("SELECT meta FROM main.nodes WHERE id=?", (mask(id),)).fetchone()
                jobs = sorted(set(json.loads(got[0] or "{}").get("jobs") or []) | {job}) if got else [job]
                if mask(id) not in before:
                    appeared.append(mask(id))
                self.node(id, "entity", label, ref, at, **{**meta, "jobs": jobs})
            gone, shown = [], {mask(i) for i in found}   # masked once (a reading of many rows: not once per row)
            for id, meta in before.items():   # a thing is gone when no job that showed it shows it any more
                if id in shown:
                    continue
                meta["jobs"] = [j for j in meta.get("jobs") or [] if j != job]
                if not meta["jobs"]:
                    meta["gone"] = at
                    gone.append(id)
                self.db.execute("UPDATE main.nodes SET meta=? WHERE id=?", (json.dumps(meta), id))
            gone.sort()
            now_edges = {(mask(s), mask(d), k) for s, d, k in edges}
            for rowid, s, d, k in self.db.execute("SELECT rowid, src, dst, kind FROM main.edges WHERE source=? AND valid_to IS NULL",
                                                  (source,)).fetchall():
                if (s, d, k) not in now_edges:
                    self.db.execute("UPDATE main.edges SET valid_to=MAX(?, valid_from) WHERE rowid=?", (at, rowid))   # the thing
                    # disappeared; a reading older than the edge (out of order) never closes it before it opened
            for s, d, k in sorted(now_edges):
                self.edge(s, d, k, source, at)
        self.seen[job] = at
        return appeared, gone

    def _perceive(self, job, rows, thing, edges):
        """The entities and structural edges a reading shows, by the job's perceive rules in the narratives (the
        records source when the reading keeps records and it has rules, else the rows source): each row (or record), in
        order, through each rule (grammar narrate_rows). `<id> is_a <type> {label, ref, weak, <meta>}` declares an
        entity, `<id> <relation> <id>` an edge. False when the job has no rules."""
        by_rows, by_records = _rules(job)
        recs = [r for r in getattr(rows, "records", None) or [] if isinstance(r, dict)] if isinstance(getattr(rows, "records", None), list) else []
        src, items = (by_records, recs) if by_records and recs else (by_rows, list(rows)) if by_rows else (None, None)
        if src is None:
            return bool(by_rows or by_records)   # rules for its records only, and a reading without any: nothing seen
        named = []
        last_src, last = self.read.get(job) or (None, {})
        last = last if last_src is src else {}   # rules reloaded: every row read again
        now = {}
        for item in items:   # a row the last reading showed unchanged declares what it declared then (rules are per row)
            key = repr(item)
            said = now[key] = last.get(key) or now.get(key) or self._declared(item, src)
            for kind, args in said:
                if kind == "thing":
                    thing(*args[:4], **args[4])
                else:
                    edges.add(args)
                    named += [args[0], args[1]]
        self.read[job] = (src, now)
        for id in named:   # an edge's end no rule declared: known by its id
            thing(id, id, weak=True)
        return True

    @staticmethod
    def _declared(item, src):
        """What one row (or record) declares through each perceive rule: [("thing", (id, label, ref, weak, meta)) or
        ("edge", (src, dst, relation))], in order."""
        out = []
        for rule in src["perceive"]:
            for st in lucy_grammar.narrate_rows([item], {**rule, "columns": src.get("columns")}):
                if not st.formal() or not st.obj:
                    continue
                if st.rel == "is_a":
                    roles = dict(st.extra)
                    label, ref = roles.pop("label", None) or st.subj, roles.pop("ref", None)
                    weak = str(roles.pop("weak", "")).casefold() in ("true", "yes")
                    meta = {k: int(v) if re.fullmatch(r"\d{1,15}", v) else v for k, v in roles.items()}
                    out.append(("thing", (st.subj, label, ref, weak, {**meta, "type": st.obj})))
                else:
                    out.append(("edge", (st.subj, st.obj, st.rel)))
        return out

    def resync(self, jobs=None):
        """Perceive the latest reading of each job (after a bus gap or at start); nothing is injected."""
        if jobs is None:
            jobs = [r[0] for r in self.state().execute("SELECT job FROM latest WHERE host=?", (lucy_store.local_host(),))]
            metric = set(lucy_config.get("collector.metric") or [])
            jobs = [j for j in jobs if j in perceived() or j not in metric]
        for job in jobs:
            at, rows = self._rows(job)
            if rows is not None and self.seen.get(job) != at:
                self.perceive(job, rows, at)

    # -- mentions ----------------------------------------------------------------------------------------------------
    def mentions(self, text, now=None, names=False):
        """Node ids a text mentions by rule: known pids and ports, paths, launchd-style service labels already
        perceived, LucyTop setting keys, and with names (an owner or voice stream line) the names of known things (an
        entity's label, its part after the last " · ") as written, case-sensitive, over the NAMES newest: a proper noun
        or an identifier, so "a fresh backup" never names Volume · Backup. Unresolved terms stay words."""
        text = mask(text)
        found = []

        def known(id):
            if self.db.execute("SELECT 1 FROM nodes WHERE id=?", (id,)).fetchone():
                found.append(id)
        for pid in _PID.findall(text):
            known(f"process:{pid}")
        for port in _PORT.findall(text):
            for (id,) in self.db.execute("SELECT id FROM nodes WHERE id IN (?, ?)", (f"port:tcp:{port}", f"port:udp:{port}")):
                found.append(id)
        for p in _PATH.findall(text):
            if mask(p) == p and len(p) <= 300:
                found.append(self.node(f"path:{p}", "entity", p, p, now, type="path"))
        for label in _LABEL.findall(text):
            known(f"service:{label}")
        for key in _KEY.findall(text):
            try:
                lucy_config.get(key)
            except (KeyError, TypeError):
                continue
            found.append(self.node(f"setting:{key}", "entity", key, key, now, type="setting"))
        words = f" {' '.join(re.findall(r'[\w.+-]+', text))} "
        for id, label in () if not names else self.db.execute("SELECT id, label FROM main.nodes WHERE kind='entity' AND json_extract(meta,'$.gone') "
                                         "IS NULL ORDER BY last_seen DESC LIMIT ?", (NAMES,)):
            name = " ".join(re.findall(r"[\w.+-]+", str(label or "").split(" · ")[-1]))
            if len(name) >= 3 and not name.replace(" ", "").isdigit() and f" {name} " in words:
                found.append(id)
        return list(dict.fromkeys(found))

    def associate(self, nodes, sigma, now=None, target=1.0, kinds=None):
        """Doc 51 mechanism 2: what was active before nodes predicted them. Each A among every voice's top
        mind.neighbours active nodes (decayed, at least mind.spread_min; the nodes themselves left out) gets A -predicts->
        B for each B, moved toward target by mind.association_rate · sigma · a(A): error-driven (sigma 0, an expected B,
        teaches nothing; target 0, a bad outcome, weakens and opens nothing). kinds: only A of these node kinds. Returns
        the links opened or moved."""
        now = self.clock() if now is None else now
        step = float(setting("association_rate"))*min(1.0, max(0.0, float(sigma or 0)))
        nodes = list(dict.fromkeys(mask(n) for n in nodes))[:int(setting("max_inputs"))]
        if step <= 0 or not nodes:
            return 0
        least, trace = float(setting("spread_min")), {}
        for voice in VOICES:
            for n, a in self._top(voice, int(setting("neighbours")), now):
                if a >= least and a > 0 and n not in nodes and (kinds is None or self.db.execute(
                        "SELECT 1 FROM nodes WHERE id=? AND kind IN ({})".format(",".join("?"*len(kinds))), (n, *kinds)).fetchone()):
                    trace[n] = max(a, trace.get(n, 0.0))
        moved = 0
        with self.db:
            for a_node, a in trace.items():
                for b in nodes:
                    before = self.db.execute("SELECT total_changes()").fetchone()[0]
                    self.edge(a_node, b, "predicts", "mind", now, created_by="mind", hebbian=step*a, target=target)
                    moved += self.db.execute("SELECT total_changes()").fetchone()[0] > before
        return moved

    # -- events ------------------------------------------------------------------------------------------------------
    def ingest(self, event):
        """One bus event -> the node ids it touched (and the voices it seeds)."""
        topic, payload = str(event.get("topic") or ""), event.get("payload")
        payload = payload if isinstance(payload, dict) else {}
        now = float(event.get("at") or self.clock())
        if topic == "bus.gap":
            self.resync()
            return []
        if topic.startswith("state.changed."):
            job = topic[len("state.changed."):]
            at, rows = self._rows(job)
            if rows is None:
                return []
            appeared, gone = self.perceive(job, rows, at)
            touched = appeared+gone
            if touched and not payload.get("baseline"):
                import lucytop.plane.tasks as lucy_tasks   # doc 51: the reading's surprise σ (the loop's perception) scales its gain
                self.inject("lucy", touched, lucy_tasks.surprise_gain(setting("gain"), event.get("surprise")))
            return touched
        if topic.startswith("journal."):
            return self._journal(payload, now)
        if topic == "episode.ended":
            id = f"episode:{payload.get('id')}"
            with self.db:
                if self.db.execute("SELECT 1 FROM nodes WHERE id=?", (mask(id),)).fetchone():
                    self.node(id, "episode", self.label(mask(id)), now=now, ended=now)
            return [mask(id)]
        if topic.startswith("action.") or topic == "task.finished":
            text = " ".join(str(v) for v in payload.values())
            with self.db:
                nodes = self.mentions(text, now)
            if topic in ("action.finished", "action.rejected"):   # mechanism 2: an act's outcome teaches what preceded it
                self.associate(nodes, 1.0, now, target=1.0 if payload.get("state") == "done" else 0.0)
            import lucytop.plane.tasks as lucy_tasks   # a gated run's surprise σ scales its gain (plan 46 T10a; none: mind.gain)
            self.inject("lucy", nodes, lucy_tasks.surprise_gain(setting("gain"), payload.get("surprise")))
            return nodes
        if topic == "mind.jump":   # a used semantic jump (mark_used): a soft similar edge, Hebbian (plan 35 T4)
            src, dst = mask(str(payload.get("src") or "")), mask(str(payload.get("dst") or ""))
            try:
                score = float(payload.get("score") or 0)
            except (TypeError, ValueError):
                return []
            known = lambda n: self.db.execute("SELECT 1 FROM nodes WHERE id=?", (n,)).fetchone()
            if not src or src == dst or not math.isfinite(score) or score < threshold("jump_similar") or \
                    not known(src) or not known(dst):
                return []
            with self.db:
                self.edge(src, dst, "similar", "engine", now, weight=score, confidence=score, created_by="engine", hebbian=True)
            return [src, dst]
        if topic in ("idea.form", "idea.revise", "idea.commit", "idea.rehydrate"):   # thought of now: in mind, its speaker's first
            who, ids = str(event.get("source") or ""), ["memory:"+str(i) for i in payload.get("ids") or [payload.get("id")] if i]
            if topic == "idea.form" and event.get("id") and payload.get("id") and payload.get("source") and who != "lucytop":
                import lucytop.knowledge.ideas as lucy_ideas
                lucy_ideas.connect_new(self.state(), event)
            spoken = topic != "idea.revise" or "claim" in payload
            if who in VOICES+("session",) and spoken and payload.get("state", "live") == "live" and float(payload.get("at") or now) > now-3600:
                speaker = str(payload.get("author") or (event.get("envelope") or {}).get("src") or "").rpartition(":")[2]
                self.listen(speaker if speaker in VOICES else "lucy", ids)
            elif who == "owner" and spoken or topic == "idea.rehydrate" and payload.get("cue"):   # the owner's, or a loop whose cue came: both voices
                for voice in VOICES:
                    self.inject(voice, ids)
            return ids
        if topic == "mind.share":
            to, sender = payload.get("to"), payload.get("from")
            if to in VOICES and sender in VOICES and to != sender:
                nodes = [n for n in (payload.get("nodes") or []) if isinstance(n, str)][:int(setting("working_set"))]
                self.inject(to, nodes, float(setting("share_gain")), tag=f"from {sender}")
                return nodes
        return []

    def _journal(self, payload, now):
        row = self.state().execute("SELECT at, source, kind, episode, text, refs FROM journal WHERE id=?",
                                   (payload.get("id"),)).fetchone()
        if row is None:
            return []
        at, source, kind, episode, text, refs = row
        try:
            refs = json.loads(refs) if refs else {}
        except ValueError:
            refs = {}
        refs = refs if isinstance(refs, dict) else {}
        pane, remembered = refs.get("pane"), refs.get("memory")
        voice = refs["voice"] if refs.get("voice") in VOICES else \
            "lucy" if source in ("collector", "task") or (source == "lucy-claude" and pane == "C") else "luke"
        speaker = refs["voice"] if refs.get("monologue") == STREAM and refs.get("voice") in (*STREAM_IDS, "owner") else None   # owner: the group chat's stream.owner (plan 44 T4b), heard by both voices
        with self.db:
            ep = self.node(f"episode:{episode}", "episode", _elide(f"{source} {kind}: {text}", 120), now=at, source=source) if episode else None
            nodes = self.mentions(text or "", at, names=speaker in ("owner", *VOICES))
            for n in nodes:
                if ep:
                    self.edge(ep, n, "mentions", "journal", at, created_by="rules")
            if remembered:   # knowledge/memory.py journals each memory it writes (remember, an approved proposal,
                nodes.append(self._memory(str(remembered), at))   # coalescing, fragmenting) with refs {"memory": id}
            if source == "lucy-claude" and isinstance(refs.get("statements"), list):   # a voice's note (knowledge/monologue.py)
                nodes += self._statements(refs["statements"], voice, payload.get("id"), at)
            new = ep and self.db.execute("SELECT created FROM main.nodes WHERE id=?", (ep,)).fetchone()[0] == at
            best = self._similar(ep, text or "", at, own=(f"line:{payload.get('id')}", f"act:{payload.get('id')}")) if new else None
        if new and speaker in ("owner", *VOICES) and refs.get("from") != "owner?":   # mechanism 2: what was active before a new line predicted
            self.associate([ep]+nodes, 1.0-max(0.0, best or 0.0), at, kinds=("entity",))   # it and what it names, by how
            # new the line is: from the things perceived (attended), never from other lines or ideas
        if speaker == "owner" and refs.get("from") == "owner?":
            pass   # a You? line (the hook couldn't tell it from a delivery): data, no owner gain for anyone
        elif speaker:   # a stream line: everyone listens (plan 44)
            self.listen(speaker, ([ep] if ep else [])+nodes, by=refs.get("from"))
        else:
            self.inject(voice, ([ep] if ep else [])+nodes)
        return ([ep] if ep else [])+nodes

    def _statements(self, lines, voice, entry, now):
        """The formal statements of a voice's note as its hypotheses (never facts: design 32 §6), between the nodes
        their terms name: a node id, a known label, else an idea node with the term as its label."""
        nodes = []
        for line in lines[:lucy_config.number("mind.note_statements", MAX_NOTE_STATEMENTS)]:
            st = lucy_grammar.parse(str(line))
            if not st.formal() or not st.obj:
                continue
            src, dst = self._term(st.subj, now), self._term(st.obj, now)
            conf = min(1.0, max(0.0, float(st.conf))) if isinstance(st.conf, (int, float)) else lucy_config.number("mind.default_conf", DEFAULT_CONF)
            try:
                self.edge(src, dst, "statement", f"journal#{entry}", now, confidence=conf, created_by=voice, rel=st.rel,
                          status="hypothesis", of=st.of, for_=st.for_, in_=st.in_, not_=bool(st.not_), test=st.extra.get(TEST))
            except ValueError:   # a proposed test that is not one: the statement is kept without it
                self.edge(src, dst, "statement", f"journal#{entry}", now, confidence=conf, created_by=voice, rel=st.rel,
                          status="hypothesis", of=st.of, for_=st.for_, in_=st.in_, not_=bool(st.not_))
            nodes += [src, dst]
        return nodes

    def _term(self, term, now):
        term = mask(term)
        if self.db.execute("SELECT 1 FROM nodes WHERE id=?", (term,)).fetchone():
            return term
        row = self.db.execute("SELECT id FROM nodes WHERE lower(label)=lower(?) ORDER BY last_seen DESC LIMIT 1", (term,)).fetchone()
        return row[0] if row else self.node(f"term:{term}", "term", term, now=now)

    def _memory(self, mid, now):
        """The node memory:<id> for a memory of state.sqlite3 (knowledge/memory.py), labelled with its text, and its
        similar edges."""
        row = self.state().execute("SELECT text, form FROM memories WHERE id=?", (mid,)).fetchone()
        text = (row[0] if row else "") or mid
        id = mask(lucy_world.IDEA+mid)
        self._similar(id, text, now)
        return id

    def _similar(self, id, text, now, own=()):
        """similar edges from the engine's top mind.similar_k at cosine >= mind.similar (memory and episode nodes).
        Returns the best cosine to anything else, own (the line's own items) left out (None: not measured)."""
        if self.similar is None or not text.strip():
            return None
        try:
            near = self.similar(text, int(setting("similar_k")))
        except Exception:
            return None
        best = None
        for other, score in near[:int(setting("similar_k"))]:
            other = mask(other)
            best = max(best or 0.0, float(score)) if other != id and other not in own else best
            if other != id and score >= threshold("similar") and other.split(":", 1)[0] in ("memory", "episode", "stack") and \
                    self.db.execute("SELECT 1 FROM nodes WHERE id=?", (other,)).fetchone():
                self.edge(id, other, "similar", "engine", now, weight=float(score), confidence=float(score), created_by="engine")
        return best

    # -- activation --------------------------------------------------------------------------------------------------
    def inject(self, voice, nodes, gain=None, tag=None, now=None):
        """Raise each node's activation in voice by gain (mind.gain) in mind.inject_form (add: capped at 1; saturating:
        a + gain·(1 - a)); spread on the next tick."""
        if voice not in VOICES:
            raise ValueError(f"unknown voice {voice!r}")
        now = self.clock() if now is None else now
        gain = float(setting("gain") if gain is None else gain)
        most = int(setting("max_inputs"))
        with self.db:
            for n in list(dict.fromkeys(mask(x) for x in nodes))[:most]:
                self._raise(voice, n, gain, now, tag, setting("inject_form"))
                if len(self.inputs[voice]) < most:
                    self.inputs[voice][n] = max(gain, self.inputs[voice].get(n, 0))

    def listen(self, speaker, nodes, by=None):
        """A stream line heard (plan 44; owner: "luke lucy and the librian are always listening to the stream"): what it
        names raises the speaker's own activation at mind.gain and every other voice's at mind.share_gain, tagged with
        the speaker (the share path's gain and tag; by: who said it in that stream, e.g. the owner's steering, else the
        speaker). Activation only: a stream line never wakes or nudges a voice."""
        for voice in VOICES:
            if voice == speaker:
                self.inject(voice, nodes)
            else:
                self.inject(voice, nodes, float(setting("share_gain")), tag=f"from {by or speaker}")

    def _raise(self, voice, node, amount, now, tag=None, form="add"):
        row = self.db.execute("SELECT a, t, tag FROM activation WHERE voice=? AND node=?", (voice, node)).fetchone()
        a = decayed(row[0], row[1], now) if row else 0.0
        a = a+amount*(1-a) if form == "saturating" else min(1.0, a+amount)
        self.db.execute("INSERT OR REPLACE INTO activation VALUES(?,?,?,?,?)",
                        (voice, node, a, now, tag if tag is not None else (row[2] if row else None)))

    def damping(self, fan):
        """How much of a node's activation passes along one edge, by its fan-out: 1/log2(2 + fan), and for a hub (more
        open edges than mind.degree_cap) also (degree_cap / fan) ** mind.hub_damping (design 37 R5)."""
        damp, cap = 1.0/math.log2(2+fan), int(setting("degree_cap"))
        return damp*(cap/fan)**float(setting("hub_damping")) if fan > cap > 0 else damp

    def neighbours(self, node, now=None, learned=True):
        """[(neighbour, weight)] over the top mind.neighbours open edges either way (soft weights decayed to now), and
        the node's fan-out. learned=False leaves the learned associations out (they spread at recall time)."""
        now = self.clock() if now is None else now
        most = int(setting("neighbours"))
        rows = []
        only = "" if learned else " AND kind!='predicts'"
        for sql in (f"SELECT dst, weight, kind, seen FROM edges WHERE src=? AND valid_to IS NULL{only} ORDER BY weight DESC LIMIT ?",
                    f"SELECT src, weight, kind, seen FROM edges WHERE dst=? AND valid_to IS NULL{only} ORDER BY weight DESC LIMIT ?"):
            rows += [(n, edge_decay(w, t, now) if k in SOFT else float(w or 0))
                     for n, w, k, t in self.db.execute(sql, (node, 2*most))]
        rows.sort(key=lambda r: -r[1])
        fan = self.db.execute("SELECT (SELECT COUNT(*) FROM edges WHERE src=? AND valid_to IS NULL)+"
                              "(SELECT COUNT(*) FROM edges WHERE dst=? AND valid_to IS NULL)", (node, node)).fetchone()[0]
        return rows[:most], fan

    def _stopped(self):
        stop = {str(s).casefold() for s in (setting("stoplist") or [])}
        return stop

    def _stopper(self):
        """stopped(node): the node or its label is on mind.stoplist (labels read once per call of this)."""
        stop, labels = self._stopped(), {}

        def stopped(n):
            if not stop:
                return False
            if n not in labels:
                row = self.db.execute("SELECT label FROM nodes WHERE id=?", (n,)).fetchone()
                labels[n] = (row[0] if row else "").casefold()
            return n.casefold() in stop or labels[n] in stop
        return stopped

    def _top(self, voice, n, now):
        """[(node, decayed activation)] of the voice's top n nodes."""
        rows = [(node, decayed(a, t, now)) for node, a, t in
                self.db.execute("SELECT node, a, t FROM activation WHERE voice=?", (voice,))]
        rows.sort(key=lambda r: (-r[1], r[0]))
        return rows[:max(0, int(n))]

    def tick(self, now=None, jumps=True):
        """Spread each voice's inputs since the last tick, mind.hops hops, then (jumps) let a voice that had inputs jump
        from its top active nodes to unlinked alike ones (_jump); note each voice's working set in its trajectory; drop
        activations decayed under mind.floor."""
        now = self.clock() if now is None else now
        least, factor, hops = float(setting("spread_min")), float(setting("spread_factor")), int(setting("hops"))
        stopped = self._stopper()
        with self.db:
            for voice in VOICES:
                frontier, self.inputs[voice] = dict(self.inputs[voice]), {}
                seeded = bool(frontier)
                for _ in range(hops):
                    nxt = {}
                    for src, amount in frontier.items():
                        if stopped(src):
                            continue
                        near, fan = self.neighbours(src, now, learned=False)
                        damp = self.damping(fan)
                        for dst, weight in near:
                            push = amount*factor*float(weight or 0)*damp
                            if push < least or stopped(dst):
                                continue
                            nxt[dst] = max(push, nxt.get(dst, 0))
                    nxt = dict(sorted(nxt.items(), key=lambda kv: -kv[1])[:int(setting("max_inputs"))])
                    for dst, push in nxt.items():
                        self._raise(voice, dst, push, now)
                    frontier = nxt
                    if not frontier:
                        break
                if jumps and seeded:
                    self._jump(voice, now, stopped)
                ws = tuple(n for n, _ in self._top(voice, int(setting("working_set")), now))
                if ws and (not self.trajectory[voice] or self.trajectory[voice][-1] != ws):
                    self.trajectory[voice].append(ws)
            floor = float(setting("floor"))
            self.db.executemany("DELETE FROM activation WHERE voice=? AND node=?",
                                [(v, n) for v, n, a, t in self.db.execute("SELECT voice, node, a, t FROM activation").fetchall()
                                 if decayed(a, t, now) < floor])

    def _jump(self, voice, now, stopped):
        """Semantic jumps (design 26 §4.7, plan 35 T4): from the voice's top mind.jump_nodes active nodes, the engine's
        mind.jump_k (at most 5) nearest at cosine >= mind.thresholds.fast.jump_similar that are nodes with no open edge
        to the source get a + a(src)·mind.spread_factor·cosine (one hop, never chained, under mind.spread_min none).
        Bounded: at most jump_nodes·jump_k raises and jump_nodes engine queries. Each jump is kept (mind.jumps_kept per
        voice, oldest dropped) until mark_used() makes it a similar edge."""
        if self.similar is None:
            return 0
        most, k = int(setting("jump_nodes")), min(JUMP_K_MAX, int(setting("jump_k")))
        if most <= 0 or k <= 0:
            return 0
        alike, factor, least = threshold("jump_similar"), float(setting("spread_factor")), float(setting("spread_min"))
        kept, made = self.jumps[voice], 0
        for src, a in [r for r in self._top(voice, 4*most, now) if not stopped(r[0])][:most]:
            try:
                near = list(self.similar(self.label(src), k))[:k]
            except Exception:
                continue
            for dst, score in near:
                dst = mask(dst)
                try:
                    score = min(1.0, float(score))
                except (TypeError, ValueError):
                    continue
                if dst == src or not math.isfinite(score) or score < alike or stopped(dst):
                    continue
                if not self.db.execute("SELECT 1 FROM nodes WHERE id=?", (dst,)).fetchone() or self.db.execute(
                        "SELECT 1 FROM edges WHERE valid_to IS NULL AND ((src=? AND dst=?) OR (src=? AND dst=?)) LIMIT 1",
                        (src, dst, dst, src)).fetchone():
                    continue
                push = a*factor*score
                if push < least:
                    continue
                self._raise(voice, dst, min(1.0, push), now)
                kept.pop(dst, None)
                kept[dst] = (src, score)
                while len(kept) > max(0, int(setting("jumps_kept"))):
                    kept.pop(next(iter(kept)))
                made += 1
        return made

    # -- anticipation (plan 35 T4, design 26 §4.7) --------------------------------------------------------------------
    def anticipate(self, voice, now=None):
        """Predict what the voice's next turn needs and keep it in its anticipated tier: seeds are its current inputs
        and its last mind.trajectory working sets (newest weigh most: 0.5 per step back), spread one hop in memory (the
        activation table is not touched); the engine's mind.anticipate_hits nearest for the top predicted nodes, scored
        prediction x cosine (without an engine: the predicted nodes themselves), become the open tier, at most
        mind.anticipate rows per voice (used ones age out first). The refs, best first."""
        if voice not in VOICES:
            raise ValueError(f"unknown voice {voice!r}")
        now = self.clock() if now is None else now
        cap, most = int(setting("anticipate")), int(setting("max_inputs"))
        factor, stopped = float(setting("spread_factor")), self._stopper()
        seeds = {n: min(1.0, max(0.0, float(g))) for n, g in self.inputs[voice].items()}
        snaps = list(self.trajectory[voice]) or [tuple(n for n, _ in self._top(voice, int(setting("working_set")), now))]
        for back, snap in enumerate(reversed(snaps)):
            for n in snap:
                seeds[n] = max(seeds.get(n, 0.0), 0.5**back)
        seeds = dict(sorted(seeds.items(), key=lambda kv: (-kv[1], kv[0]))[:most])
        pred = dict(seeds)
        for src, w in seeds.items():
            if stopped(src):
                continue
            near, fan = self.neighbours(src, now)
            damp = self.damping(fan)
            for dst, weight in near:
                if not stopped(dst):
                    pred[dst] = max(pred.get(dst, 0.0), w*factor*float(weight or 0)*damp)
        top = [n for n, _ in sorted(pred.items(), key=lambda kv: (-kv[1], kv[0]))][:max(0, cap)]
        items = {}
        if self.similar is None:
            items = {n: pred[n] for n in top}
        else:
            hits = int(setting("anticipate_hits"))
            for n in top:
                if len(items) >= cap:
                    break
                try:
                    near = list(self.similar(self.label(n), hits))[:hits]
                except Exception:
                    continue
                for ref, score in near:
                    ref = mask(ref)
                    try:
                        value = pred[n]*min(1.0, max(0.0, float(score)))
                    except (TypeError, ValueError):
                        continue
                    if ref != n and math.isfinite(value):
                        items[ref] = max(items.get(ref, 0.0), value)
        chosen = sorted(items.items(), key=lambda kv: (-kv[1], kv[0]))[:max(0, cap)]
        with self.db:
            self.db.execute("DELETE FROM anticipated WHERE voice=? AND used=0", (voice,))
            self.db.executemany("INSERT OR REPLACE INTO anticipated(voice, ref, score, at, used) VALUES(?,?,?,?,0)",
                                [(voice, ref, round(min(1.0, max(0.0, score)), 6), now) for ref, score in chosen])
            self.db.execute("DELETE FROM anticipated WHERE voice=? AND rowid NOT IN (SELECT rowid FROM anticipated "
                            "WHERE voice=? ORDER BY used, at DESC, score DESC LIMIT ?)", (voice, voice, max(0, cap)))
            self._count(voice, made=len(chosen))
        return [ref for ref, _ in chosen]

    def _count(self, voice, made=0, used=0):
        key = f"anticipated.{voice}"
        row = self.db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        got = json.loads(row[0]) if row else {}
        got = {"made": int(got.get("made", 0))+made, "used": int(got.get("used", 0))+used}
        self.db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (key, json.dumps(got)))
        return got

    def mark_used(self, voice, refs, now=None):
        """What a turn of the voice actually used (refs: node ids or recall hit ids): anticipated items among them count
        as used (once each); a semantic jump among them becomes a similar edge through ingest. The anticipated items
        newly used."""
        if voice not in VOICES:
            raise ValueError(f"unknown voice {voice!r}")
        now = self.clock() if now is None else now
        refs = list(dict.fromkeys(mask(r) for r in refs if isinstance(r, str)))[:int(setting("max_inputs"))]
        hit = 0
        with self.db:
            for ref in refs:
                hit += self.db.execute("UPDATE anticipated SET used=1 WHERE voice=? AND ref=? AND used=0", (voice, ref)).rowcount
            if hit:
                self._count(voice, used=hit)
        for ref in refs:
            jump = self.jumps[voice].pop(ref, None)
            if jump is not None:
                self.ingest({"topic": "mind.jump", "payload": {"voice": voice, "src": jump[0], "dst": ref, "score": jump[1]},
                             "at": now})
        mids = [r[len("memory:"):] for r in refs if r.startswith("memory:m:")]
        if mids:   # doc 51: a memory a turn used is a use that helped: its accessibility rises by spaced use (never its confidence)
            import lucytop.knowledge.memory as lucy_memory
            for mid in mids:
                lucy_memory.use(self.state(), mid, now)
        return hit

    def anticipation_rate(self, voice=None):
        """Anticipated items used / anticipated items made (one voice, or both), or None before any was made."""
        made = used = 0
        for v in ((voice,) if voice else VOICES):
            row = self.db.execute("SELECT value FROM meta WHERE key=?", (f"anticipated.{v}",)).fetchone()
            got = json.loads(row[0]) if row else {}
            made, used = made+int(got.get("made", 0)), used+int(got.get("used", 0))
        return used/made if made else None

    # -- mind.now (plan 44 T4d, ToM 4): each voice's current focus, with hysteresis --------------------------------
    def now_of(self, voice, raw=False):
        """{what, ref, by, at} of the voice's current focus (mind meta now.<voice>), or None. A focus on a thing a cloud
        model may not see (cloud_node: a kept-local page or its terms) reads mind.now.kept_local instead of its words
        (plan 42 x 44: the header, card, graph, status line and context all read it here); raw: as stored (update_now)."""
        row = self.db.execute("SELECT value FROM meta WHERE key=?", (NOW+voice,)).fetchone()
        try:
            got = json.loads(row[0]) if row else None
        except ValueError:
            got = None
        got = got if isinstance(got, dict) and got.get("what") else None
        if got and not raw and got.get("ref") and not Mind.cloud_node(self, str(got["ref"])):
            got = {**got, "what": str(setting("now.kept_local"))}
        return got

    def _strength(self, cur, now):
        """How strongly the current focus holds now: its node's decayed activation, or for the owner's line its
        weight (1) decayed from when it was said."""
        if cur.get("ref"):
            row = self.db.execute("SELECT a, t FROM activation WHERE voice=? AND node=?", (cur["voice"], cur["ref"])).fetchone()
            return decayed(row[0], row[1], now) if row else 0.0
        return decayed(1.0, float(cur.get("at") or now), now)

    def set_now(self, voice, what, ref=None, by="mind", now=None):
        """Make what the voice's current focus at once (the owner's latest line; or update_now's winner): stored and
        published as the bus act mind.now {voice, what, ref, by}. True when it changed."""
        now = self.clock() if now is None else now
        what = mask(" ".join(str(what).split()))[:int(setting("now.owner_chars")) if by == "owner" else int(setting("line_chars"))]
        cur = self.now_of(voice, raw=True)
        if not what or (cur and cur.get("what") == what and cur.get("ref") == ref):
            return False
        got = {"voice": voice, "what": what, "ref": ref, "by": by, "at": now}
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (NOW+voice, json.dumps(got)))
        lucy_store.publish(self.state(), "mind.now", voice, got)
        return True

    def update_now(self, voice, now=None):
        """The voice's focus follows its working set's top thing only when that beats the current focus by
        mind.now.margin (hysteresis: no flicker between near-equal things). True when it changed."""
        now = self.clock() if now is None else now
        top = next(iter(self.working_set(voice, 1, now)), None)   # an idea; the owner's lines set it themselves (_hear: to whom)
        if top is None:
            return False
        cur = self.now_of(voice, raw=True)
        if cur and cur.get("ref") == top["id"]:
            return False
        if cur and float(top["a"]) < self._strength({**cur, "voice": voice}, now)+float(setting("now.margin")):
            return False
        return self.set_now(voice, top["label"], top["id"], "mind", now)

    # -- reading -----------------------------------------------------------------------------------------------------
    def working_set(self, voice, n=None, now=None):
        """The voice's top n (mind.working_set) ideas by decayed activation: [{id, kind, label, line, pointers, a, tag}]. The
        things of the machine have activation too (active()), and raise the ideas about them; they are not in mind."""
        return self.active(voice, n, now, f"node {lucy_world.NEW} AND EXISTS (SELECT 1 FROM graph.ideas i WHERE 'memory:'||i.id=node AND i.state='live')")

    def active(self, voice, n=None, now=None, only="1"):
        """What is active for a voice, ideas and things alike, in working_set's shape."""
        if voice not in VOICES:
            raise ValueError(f"unknown voice {voice!r}")
        now = self.clock() if now is None else now
        n = int(setting("working_set") if n is None else n)
        rows = [(node, decayed(a, t, now), tag) for node, a, t, tag in
                self._active_rows(voice, only)]
        rows.sort(key=lambda r: -r[1])
        out = []
        for node, a, tag in rows[:n]:
            if not self.cloud_node(node):
                continue   # a page node of a Stacks page no cloud model may see (a kept-local kind), or a term only it names
            got = self.db.execute("SELECT kind, label FROM nodes WHERE id=?", (node,)).fetchone()
            kind, label = got if got else ("entity", node)
            out.append({"id": node, "kind": kind, "label": label, "line": self._line(node, label),
                        "pointers": self._pointers(node), "a": round(a, 4), "tag": tag})
        return lucy_store.mask(out)

    def _active_rows(self, voice, only):
        try:
            return self.db.execute(f"SELECT node, a, t, tag FROM activation WHERE voice=? AND {only}", (voice,)).fetchall()
        except sqlite3.OperationalError as exc:
            if "graph.ideas" not in str(exc):
                raise
            return []   # no graph of ideas yet: nothing in mind

    def _memory_cloud(self, mid):
        """stacks.cloud_ok on memory mid's row (hints.local_only, sources naming a refused page), read-only from the
        state store; a store that can't be read: refused (fail closed)."""
        try:
            row = self.db.execute("SELECT local_only, source FROM graph.ideas WHERE id=?", (mid,)).fetchone()
        except sqlite3.OperationalError:
            row = None
        if row is not None:
            return not row[0] and lucy_stacks.cloud_ok({"kind": "memory", "sources": row[1]})
        import lucytop.knowledge.recall as lucy_recall
        db = lucy_recall._state_db()
        if db is None:
            return not lucy_store.path().is_file()   # no store at all: no memory there to be local-only
        try:
            row = db.execute("SELECT hints, sources FROM memories WHERE id=?", (mid,)).fetchone()
        except sqlite3.Error:
            return False
        finally:
            db.close()
        return row is None or lucy_stacks.cloud_ok({"kind": "memory", "hints": row[0], "sources": row[1]})

    def cloud_node(self, node):
        """True when a cloud model may see node (stacks.cloud_ok, the one boundary): not a refused page's node, and not a
        term that only refused pages name (every open edge on it, among its newest mind.branch_limit, has such a
        source)."""
        if str(node).startswith(FIXED) and not lucy_stacks.cloud_ok({"src": node}):
            return False
        if str(node).startswith("memory:") and not Mind._memory_cloud(self, str(node)[len("memory:"):]):   # a Reader too
            return False   # a local-only memory's node: its label is the memory's text
        most = int(setting("branch_limit"))
        sources = [str(r[0] or "") for r in self.db.execute(
            "SELECT source FROM (SELECT source FROM edges WHERE src=? AND valid_to IS NULL LIMIT ?) UNION ALL "
            "SELECT source FROM (SELECT source FROM edges WHERE dst=? AND valid_to IS NULL LIMIT ?)", (node, most, node, most))]
        pages = [s for s in sources if lucy_stacks.STACK_REF in s]
        return len(pages) < len(sources) or not pages or any(lucy_stacks.cloud_ok({"source": s}) for s in pages)

    def _line(self, node, label):
        """The node's newest structural facts (each direction its own indexed branch with its own LIMIT: a hub's soft
        links are never read, design 37 R5), else its label."""
        if str(node).startswith(lucy_world.IDEA):   # an idea says itself
            return _elide(label, int(setting("line_chars")))
        cap, kinds = int(setting("line_chars")), ",".join("'"+k.replace("'", "''")+"'" for k in structural() or ("",))
        facts = [r[0] for r in self._indexed(
            f"SELECT text, source FROM (SELECT text, valid_from, source FROM (SELECT text, valid_from, source FROM main.edges {{src}} "
            f"WHERE src=? AND kind IN ({kinds}) AND valid_to IS NULL ORDER BY valid_from DESC LIMIT 3) UNION ALL SELECT text, "
            f"valid_from, source FROM (SELECT text, valid_from, source FROM main.edges {{dst}} WHERE dst=? AND kind IN ({kinds}) AND "
            "valid_to IS NULL ORDER BY valid_from DESC LIMIT 3)) ORDER BY valid_from DESC LIMIT 3", (node, node),
            src="INDEXED BY edges_src_kind", dst="INDEXED BY edges_dst_kind")
            if lucy_stacks.STACK_REF not in str(r[1] or "") or lucy_stacks.cloud_ok({"source": r[1]})]
        line = " · ".join(facts) if facts else label
        return line if len(line) <= cap else line[:cap-1]+"…"

    def _indexed(self, sql, args, **hints):
        """Rows of sql with its {name} index hints (design 37 R5: the planner, without statistics, would read a hub's
        whole edges_src range); a mind file without those indexes yet (a read-only open of an older file) runs it plain."""
        try:
            return self.db.execute(sql.format(**hints), args).fetchall()
        except sqlite3.OperationalError as exc:
            if "no such index" not in str(exc):
                raise
            return self.db.execute(sql.format(**{k: "" for k in hints}), args).fetchall()

    def _pointers(self, node):
        """Up to 3 memory or concept nodes linked to node, among its strongest mind.branch_limit open edges each way
        (design 37 R5: a LIMIT per branch, so a hub is never read whole)."""
        most = int(setting("branch_limit"))
        return [r[0] for r in self.db.execute(
            "SELECT DISTINCT n.id FROM (SELECT * FROM (SELECT dst AS other, weight FROM edges WHERE src=? AND valid_to IS NULL "
            "ORDER BY weight DESC LIMIT ?) UNION ALL SELECT * FROM (SELECT src AS other, weight FROM edges WHERE dst=? AND "
            "valid_to IS NULL ORDER BY weight DESC LIMIT ?)) e JOIN nodes n ON n.id=e.other WHERE n.kind IN ('memory','concept') "
            "ORDER BY e.weight DESC LIMIT 3", (node, most, node, most))]

    def render(self, voice, budget_bytes, now=None):
        """The working set as plain lines within budget_bytes (masked; fencing is the hook's job, Task 11)."""
        lines, used = [], 0
        for item in self.working_set(voice, now=now):
            line = f"- {item['label']}: {item['line']}" if item["line"] != item["label"] else f"- {item['label']}"
            if item["pointers"]:
                line += f" [{', '.join(item['pointers'])}]"
            if item["tag"]:
                line += f" ({item['tag']})"
            size = len(line.encode())+1
            if used+size > budget_bytes:
                break
            lines.append(line)
            used += size
        return "\n".join(lines)

    def share(self, from_voice, to_voice, nodes, reason):
        """Publish mind.share {from, to, nodes, reason} (pointers only); the receiver's ingest injects them."""
        if from_voice not in VOICES or to_voice not in VOICES or from_voice == to_voice:
            raise ValueError("share goes from one voice to the other")
        nodes = [n for n in nodes if self.cloud_node(mask(n))]   # the one boundary: shared pointers stay cloud-safe
        payload = {"from": from_voice, "to": to_voice, "nodes": [mask(n) for n in nodes][:int(setting("working_set"))],
                   "reason": mask(reason)[:200]}
        if self.publish is not None:
            return self.publish("mind.share", payload)
        return lucy_store.publish(self.state(), "mind.share", from_voice, payload)

    def page(self, hit, now=None):
        """A recalled Stacks page (a hit of kind "stack") as its `page` node stack:<path> (label its masked title; the
        body is never stored), with its similar edges: soft, so they fade like any (mind.edge_half_life_days) and are
        strengthened when seen again. Returns the node id."""
        now = self.clock() if now is None else now
        meta = {k: hit[k] for k in ("stack_kind", "cite", "status") if isinstance(hit.get(k), str)}
        id = self.node(str(hit["id"]), "page", str(hit.get("title") or hit.get("ref") or hit["id"])[:200],
                       str(hit.get("ref") or ""), now, **meta)
        self._similar(id, str(hit.get("text") or ""), now)
        return id

    def references(self, docs, nodes, gone=(), now=None):
        """The weak references and sets of changed library docs into the mind (plan 42 T4b; owner: "links are weak"):
        docs [{id, refs: [doc ids], members: [doc ids], owner: bool, conf}] (refs and members already resolved and
        cloud-checked by the librarian), nodes {doc id: (node kind page|memory, label, ref)} for every end. Each
        reference is a soft `mentions` edge doc -> target (source the doc, created_by librarian); each set member a
        soft `mentions` edge member -> set whose statement is `member part_of set` (source the set): a hypothesis, a
        `fact` from the owner only when owner is set (an owner door recorded the members). They are the existing soft
        edges: they fade (mind.edge_half_life_days) and are strengthened when the doc changes again. A doc's edges it no
        longer lists, and every edge of a doc in gone, are closed (kept). Nothing is stored about the link itself.
        Returns the edges written or strengthened."""
        now = self.clock() if now is None else now
        made = 0

        def end(id):
            if id not in nodes:
                return None
            kind, label, ref = nodes[id]
            return self.node(id, kind, str(label or id)[:200], ref, now, **({"memory": ref} if kind == "memory" else {}))
        with self.db:   # what a doc no longer lists is closed first, so a pair another doc still names is written anew
            for doc in [*docs, *({"id": g} for g in gone)]:
                src = mask(doc["id"])
                keep = {(src, mask(t)) for t in doc.get("refs") or () if t in nodes} | \
                    {(mask(m), src) for m in doc.get("members") or () if m in nodes}
                for rowid, a, b in self.db.execute("SELECT rowid, src, dst FROM main.edges WHERE source=? AND kind='mentions' AND "
                                                   "created_by IN ('librarian', 'owner') AND valid_to IS NULL", (src,)).fetchall():
                    if (a, b) not in keep:
                        self.db.execute("UPDATE main.edges SET valid_to=MAX(?, valid_from) WHERE rowid=?", (now, rowid))
            for doc in docs:
                src = end(doc["id"])
                if src is None:
                    continue
                for target in doc.get("refs") or ():
                    dst = end(target)
                    if dst is not None and dst != src:
                        self.edge(src, dst, "mentions", src, now, created_by="librarian")
                        made += 1
                for member in doc.get("members") or ():
                    one = end(member)
                    if one is not None and one != src:
                        made += 1
                        self._member(one, src, bool(doc.get("owner")), doc.get("conf"), now)
        return made

    def _member(self, member, set_node, owner, conf, now):
        """member part_of set_node as a soft `mentions` edge (one per pair: a member that also names the set in its
        text keeps this one, the set's statement): a hypothesis from the librarian, or the owner's fact."""
        status, by = ("fact", "owner") if owner else ("hypothesis", "librarian")
        conf = float(conf) if isinstance(conf, (int, float)) and not isinstance(conf, bool) and 0 < conf <= 1 else 1.0
        row = self.db.execute("SELECT rowid, rel, status FROM main.edges WHERE src=? AND dst=? AND kind='mentions' AND "
                              "valid_to IS NULL", (member, set_node)).fetchone()
        if row is not None and (row[1] != "part_of" or row[2] != status):
            st = statement(self.label(member), "part_of", self.label(set_node), from_=by, status=status,
                           conf=None if conf == 1.0 else round(conf, 3))
            self.db.execute("UPDATE main.edges SET rel='part_of', status=?, created_by=?, source=?, confidence=?, weight=1.0, "
                            "seen=?, text=?, roles=? WHERE rowid=?", (status, by, set_node, conf, now, mask(st.text),
                                                                      mask(lucy_grammar.render(st)), row[0]))
            return
        self.edge(member, set_node, "mentions", set_node, now, confidence=conf, created_by=by, rel="part_of", status=status)

    def backlinks(self, node, n=None):
        """What "Referenced by" and "In sets" show for node, computed now from the open mention edges (never stored):
        {"referenced_by": [ids], "in_sets": [ids]}, each at most n (mind.branch_limit), cloud-checked (stacks.cloud_ok)."""
        most = int(setting("branch_limit") if n is None else n)
        node = mask(node)
        refs = [r[0] for r in self.db.execute("SELECT src FROM main.edges WHERE dst=? AND kind='mentions' AND COALESCE(rel, "
                                              "'mentions')='mentions' AND valid_to IS NULL ORDER BY seen DESC LIMIT ?",
                                              (node, most)) if self.cloud_node(r[0])]
        sets = [r[0] for r in self.db.execute("SELECT dst FROM main.edges WHERE src=? AND kind='mentions' AND rel='part_of' AND "
                                              "valid_to IS NULL ORDER BY seen DESC LIMIT ?", (node, most)) if self.cloud_node(r[0])]
        return {"referenced_by": refs, "in_sets": sets}

    def on_recall(self, agent, hits):
        """What an agent recalled joins its activation (design 26 §4.6 step 5): hits that are nodes already, and every
        Stacks page, which becomes (or wakes) its page node (plan 42 T4a)."""
        if agent in VOICES:
            with self.db:
                for h in hits:
                    if h.get("kind") == "stack" and str(h.get("id") or "").startswith(FIXED):
                        self.page(h)
            ids = [h["id"] for h in hits if self.db.execute("SELECT 1 FROM nodes WHERE id=?", (h["id"],)).fetchone()]
            if ids:
                self.inject(agent, ids, float(setting("recall_gain")))
            eps = [e for h in hits if h.get("episode") and self.db.execute(   # a recalled line spreads from its episode
                "SELECT 1 FROM nodes WHERE id=?", (e := mask(f"episode:{h['episode']}"),)).fetchone()]
            if ids or eps:
                self.recall_spread(agent, list(dict.fromkeys(ids+eps)))

    def recall_spread(self, voice, ids, now=None):
        """Doc 51 mechanism 2, spreading at recall time: what each recalled node predicts (its strongest mind.neighbours
        open predicts links, decayed) joins the voice's activation at recall_gain · spread_factor · weight, one hop;
        under mind.spread_min nothing. Returns {node: amount}."""
        now = self.clock() if now is None else now
        gain, least, got = float(setting("recall_gain"))*float(setting("spread_factor")), float(setting("spread_min")), {}
        for src in ids:
            for dst, w, seen in self.db.execute("SELECT dst, weight, seen FROM edges WHERE src=? AND kind='predicts' AND "
                                                "valid_to IS NULL ORDER BY weight DESC LIMIT ?", (src, int(setting("neighbours")))):
                push = gain*edge_decay(w, seen, now)
                if push >= least and dst not in ids:
                    got[dst] = max(push, got.get(dst, 0.0))
        with self.db:
            for dst, push in got.items():
                self._raise(voice, dst, push, now, tag="recall")
        return got

    # -- the graph (design 32 §14): read only ---------------------------------------------------------------------
    def graph(self, voice=None, around=None, hops=None, n=None, now=None):
        """(nodes, edges) to draw or export. around: that node and its neighbours mind.hops (or hops) hops out over the
        strongest open edges; else voice: its top n (mind.graph_nodes) working set; else the whole graph. Edges: the
        open ones between those nodes, and contradicted ones (drawn crossed). Activation and tags are the voice's."""
        now = self.clock() if now is None else now
        n = int(setting("graph_nodes") if n is None else n)
        act = {}
        if voice is not None:
            act = {r[0]: (decayed(r[1], r[2], now), r[3]) for r in
                   self.db.execute("SELECT node, a, t, tag FROM activation WHERE voice=?", (voice,))}
        if around is not None:
            start = mask(around)
            if not self.db.execute("SELECT 1 FROM nodes WHERE id=?", (start,)).fetchone():
                return [], []
            ids, frontier = [start], [start]
            for _ in range(int(setting("hops") if hops is None else hops)):
                nxt = []
                for node in frontier:
                    for dst, _w in self.neighbours(node, now)[0]:
                        if dst not in ids and len(ids) < n:
                            ids.append(dst)
                            nxt.append(dst)
                frontier = nxt
        elif voice is not None:
            ids = [i for i, _ in sorted(act.items(), key=lambda kv: -kv[1][0])[:n]]
        else:
            ids = None
        rows = self.db.execute("SELECT id, kind, label, ref FROM nodes").fetchall() if ids is None else \
            [r for i in ids for r in self.db.execute("SELECT id, kind, label, ref FROM nodes WHERE id=?", (i,)).fetchall()]
        nodes = [{"id": r[0], "kind": r[1], "label": r[2], "ref": r[3], "a": round(act.get(r[0], (0.0,))[0], 4),
                  "tag": act.get(r[0], (0, None))[1]} for r in rows]
        keep = {x["id"] for x in nodes}
        cols = "src, dst, kind, rel, status, weight, confidence, source, created_by, text, roles, valid_from, valid_to"
        where = "(valid_to IS NULL OR status='contradicted')"
        if ids is None:
            found = self.db.execute(f"SELECT {cols} FROM edges WHERE {where}").fetchall()
        else:   # by the pair (edges_open, and the closed rows of src): a hub's other links are never read (R5)
            marks = ",".join("?"*len(keep))
            found = [r for i in keep for sql, hint in (
                (f"SELECT {cols} FROM edges {{h}} WHERE src=? AND dst IN ({marks}) AND valid_to IS NULL", "INDEXED BY edges_open"),
                (f"SELECT {cols} FROM edges {{h}} WHERE src=? AND valid_to IS NOT NULL AND status='contradicted' AND dst IN ({marks})",
                 "INDEXED BY edges_src")) for r in self._indexed(sql, (i, *keep), h=hint)]
        names = cols.split(", ")
        nodes = [x for x in nodes if self.cloud_node(x["id"])]   # the one boundary: no kept-local page or its terms
        edges = [e for e in (dict(zip(names, r)) for r in found)
                 if not any(lucy_stacks.STACK_REF in str(e[k] or "") for k in ("source", "src", "dst")) or lucy_stacks.cloud_ok(
                     {k: e[k] for k in ("source", "src", "dst")})]
        return lucy_store.mask(nodes), lucy_store.mask(edges)

    # -- the cap -----------------------------------------------------------------------------------------------------
    def used_mb(self):
        page, count, free = (self.db.execute(f"PRAGMA {p}").fetchone()[0] for p in ("page_size", "page_count", "freelist_count"))
        return (count-free)*page/(1 << 20)

    def _drop_nodes(self, ids, now):
        """Delete nodes with their edges and activation, in the caller's transaction; their hypotheses are retired
        instead (kept in history, never deleted)."""
        for start in range(0, len(ids), 500):
            part = ids[start:start+500]
            marks = ",".join("?"*len(part))
            for end in ("src", "dst"):
                self.db.execute(f"UPDATE main.edges SET status='retired', valid_to=? WHERE {end} IN ({marks}) AND "
                                f"status='hypothesis' AND valid_to IS NULL", [now]+part)
                self.db.execute(f"DELETE FROM main.edges WHERE {end} IN ({marks}) AND {PRUNABLE}", part)
            self.db.execute(f"DELETE FROM activation WHERE node IN ({marks})", part)
            self.db.execute(f"DELETE FROM main.nodes WHERE id IN ({marks})", part)

    def _batches(self, select, args, nodes=False, until_cap=False, now=None):
        """Run select (rowids of edges, or node ids) in mind.prune_batch batches, deleting each; until_cap: only while over
        mind.max_mb. Returns how many went."""
        batch, gone = int(setting("prune_batch")), 0
        while not until_cap or self.used_mb() > float(setting("max_mb")):
            with self.db:
                ids = [r[0] for r in self.db.execute(select+" LIMIT ?", (*args, batch))]
                if nodes:
                    self._drop_nodes(ids, now)
                else:
                    self.db.executemany("DELETE FROM main.edges WHERE rowid=?", [(i,) for i in ids])
            gone += len(ids)
            if len(ids) < batch:
                break
        return gone

    def _exempt_nodes(self):
        """A SQL condition on nodes.id: not an end of an open hypothesis the cap may not retire (pinned, or held by an
        open plan, chain or Decision), so pruning never retires those through their node (design 32 §16)."""
        held = {tuple(h) for h in (self.held() or ())}
        ends = set()
        for src, kind, dst, pinned in self.db.execute("SELECT src, kind, dst, pinned FROM main.edges WHERE status='hypothesis' "
                                                      "AND valid_to IS NULL"):
            if pinned or (src, kind, dst) in held:
                ends |= {src, dst}
        for src, dst in self.db.execute(f"SELECT src, dst FROM main.edges WHERE {FIXED_ROW} AND valid_to IS NULL"):
            ends |= {src, dst}   # the owner's fixed truths are hard: never pruned through their ends
        self.db.execute("CREATE TEMP TABLE IF NOT EXISTS exempt_nodes(id TEXT PRIMARY KEY)")
        with self.db:
            self.db.execute("DELETE FROM temp.exempt_nodes")
            self.db.executemany("INSERT INTO temp.exempt_nodes VALUES(?)", [(n,) for n in ends])
        return "id NOT IN (SELECT id FROM temp.exempt_nodes)"

    def prune(self, now=None):
        """Upkeep, every pass: soft edges whose decayed weight fell under mind.prune_weight, and things the collector
        has not shown for mind.gone_days (with their edges and activation). Then, while over mind.max_mb, the oldest and
        weakest first: closed edges, soft edges by decayed weight, ended episodes past mind.episode_days, then any node
        the collector does not show now, least recently seen first. Each in mind.prune_batch short transactions.
        Hypotheses are never deleted here: the cap (cap_hypotheses) retires them, and retired ones stay."""
        now = self.clock() if now is None else now
        soft = ",".join(f"'{k}'" for k in SOFT)
        weak = float(setting("prune_weight"))
        dropped = self._batches(f"SELECT rowid FROM main.edges WHERE kind IN ({soft}) AND mind_decay(weight, seen, ?)<? AND {PRUNABLE} "
                                f"AND {OWNER_SET}",
                                (now, weak))
        keep = self._exempt_nodes()
        dropped += self._batches(f"SELECT id FROM main.nodes WHERE json_extract(meta,'$.gone')<? AND {keep}",
                                 (now-86400*float(setting("gone_days")),), nodes=True, now=now)
        steps = ((f"SELECT rowid FROM main.edges WHERE valid_to IS NOT NULL AND {PRUNABLE} ORDER BY valid_to", (), False),
                 (f"SELECT rowid FROM main.edges WHERE kind IN ({soft}) AND {PRUNABLE} AND {OWNER_SET} ORDER BY mind_decay(weight, "
                  "seen, ?), seen", (now,), False),
                 (f"SELECT id FROM main.nodes WHERE kind='episode' AND json_extract(meta,'$.ended')<? AND {keep} ORDER BY last_seen",
                  (now-86400*float(setting("episode_days")),), True),
                 (f"SELECT id FROM main.nodes WHERE {keep} AND NOT (kind='entity' AND json_extract(meta,'$.gone') IS NULL AND "
                  "json_array_length(COALESCE(json_extract(meta,'$.jobs'),'[]'))>0) ORDER BY last_seen", (), True))
        for select, args, nodes in steps:
            if self.used_mb() <= float(setting("max_mb")):
                break
            dropped += self._batches(select, args, nodes, until_cap=True, now=now)
        return dropped


# -- the owner's views (plan 29 Task 13): Control's Mind row and `--mind show [lucy|luke]`; read-only ------------------


class Reader:
    """Just enough of a Mind for its read-only lookups (now_of) on a read_only() connection: no schema, no writes."""
    def __init__(self, db):
        self.db = db


def nows(wait=.2):
    """{voice: what} of each voice's current focus (mind.now, plan 44 T4d), read-only and bounded; {} when the mind
    can't be read (the status line, the column headers). A record or a raw internal is said in words, as the Mind
    window says it (attention.now_words; display only)."""
    import lucytop.knowledge.attention as lucy_attention
    db = read_only(wait=wait)
    if db is None:
        return {}
    try:
        return {v: lucy_attention.now_words(got) for v in VOICES if (got := Mind.now_of(Reader(db), v))}
    except sqlite3.Error:
        return {}
    finally:
        db.close()


def cut(text, most):
    """text cut to most cells with … and made safe for tmux's drawing (# doubled: never a style, range or format)."""
    text = " ".join(str(text).split())
    if len(text) > most:   # at a word, never a number in part (core/text.cut_words)
        from lucytop.core.text import cut_words
        text = cut_words(text, max(0, most-1))+"…"
    return text.replace("#", "##")


def open_read(wait=.5):
    """A read-only connection to an existing mind.sqlite3, or None when there is none yet (never created to be shown)."""
    return read_only(wait=wait)


def monologue_today(state, now=None):
    """Stream entries since local midnight (events stream.<voice>, and the old shared MONOLOGUE, in the state store)."""
    t = time.localtime(time.time() if now is None else now)
    day = time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0, 0, 0, -1))
    marks = ",".join("?"*len(VOICES))
    return state.execute(f"SELECT COUNT(*) FROM events WHERE topic IN (?,{marks}) AND at>=?",
                         (MONOLOGUE, *(f"{STREAM}.{v}" for v in VOICES), day)).fetchone()[0]


def overview(now=None, db=None):
    """The Mind row's numbers: {nodes, edges (open), working: {voice: working-set size}, hypotheses (Mind.hypotheses()),
    monologue (entries today)}; None when the mind has not started (no mind.sqlite3)."""
    now = time.time() if now is None else now
    own = db is None
    db = open_read() if own else db
    if db is None:
        return None
    try:
        cap = int(setting("working_set"))
        working = {v: min(cap, db.execute("SELECT COUNT(*) FROM activation WHERE voice=?", (v,)).fetchone()[0]) for v in VOICES}
        out = {"nodes": db.execute("SELECT COUNT(*) FROM nodes").fetchone()[0],
               "edges": db.execute("SELECT COUNT(*) FROM edges WHERE valid_to IS NULL").fetchone()[0],
               "working": working, "hypotheses": Mind(db=db, clock=lambda: now).hypotheses()}
    finally:
        if own:
            db.close()
    with lucy_store.connect() as state:
        out["monologue"] = monologue_today(state, now)
    return out


def _show(args, out):
    """--mind show [lucy|luke]: the mind's size, the hypotheses against their cap, today's monologue count and each
    voice's Attention card, the Mind window's (plan 44 T5; masked), read-only."""
    db = open_read()
    if db is None:
        print("mind: not started yet (the librarian starts it)", file=out)
        return 0
    try:
        now = time.time()
        got = overview(now, db)
        h = got["hypotheses"]
        print(f"mind: {got['nodes']} nodes, {got['edges']} edges · monologue {got['monologue']} today", file=out)
        print(f"hypotheses {h['count']} of {h['max']} ("
              + ", ".join(f"{v} {h['per_voice'].get(v, 0)}" for v in VOICES)
              + f" of {h['max_per_voice']} each; {h['retired']} retired)", file=out)
        import shutil
        import lucytop.knowledge.attention as lucy_attention
        import lucytop.ui.mindwindow as lucy_mindwindow
        for voice in (args[1:] or VOICES):
            card = lucy_attention.attention(voice, mind_db=db, now=now).as_dict()
            print("\n"+"\n".join(lucy_mindwindow.attention_card(voice, card, shutil.get_terminal_size().columns)), file=out)
    finally:
        db.close()
    return 0


# -- drawing and exporting the graph (design 32 §14): read-only, masked ------------------------------------------------

def _plain(text, most=None):
    """One masked line with no control characters (graph labels, export values)."""
    return lucy_layout.cap(lucy_layout.one_line(mask("" if text is None else text)), most)


def _mermaid_text(text, most):
    return _plain(text, most).replace('"', "#quot;").replace("<", "#lt;").replace(">", "#gt;").replace("|", "#124;")


def mermaid(nodes, edges):
    """A Mermaid flowchart: nodes labelled (activation when the voice holds it, the sender of a shared item), edges
    labelled with the relation: a fact solid, a hypothesis dashed, a contradicted statement crossed."""
    ids = {x["id"]: f"n{i}" for i, x in enumerate(nodes)}
    out = ["flowchart LR"]
    for x in nodes:
        label = _mermaid_text(x["label"] or x["id"], 80)
        if x.get("a"):
            label += f" ({x['a']:.2f})"
        if x.get("tag"):
            label += f" ({_mermaid_text(x['tag'], 30)})"
        a = x.get("a") or 0
        cls = "shared" if x.get("tag") else "hot" if a >= .66 else "warm" if a >= .33 else "cool"
        out.append(f'  {ids[x["id"]]}["{label}"]:::{cls}')
    for e in edges:
        if e["src"] in ids and e["dst"] in ids:
            arrow = "--x" if e["status"] == "contradicted" else "-.->" if e["status"] in ("hypothesis", "retired") else "-->"
            out.append(f"  {ids[e['src']]} {arrow}|{_mermaid_text(e['rel'] or e['kind'], 40)}| {ids[e['dst']]}")
    out += ["  classDef hot stroke-width:3px", "  classDef warm stroke-width:2px", "  classDef cool stroke-width:1px",
            "  classDef shared stroke-dasharray:4"]
    return "\n".join(out)


def compact(edges):
    """The edges' compact statements (grammar.render: `subj rel obj {role: value}`), or their sentence."""
    return [_plain(e.get("roles") or e.get("text") or f"{e['src']} {e['kind']} {e['dst']}") for e in edges]


def _cypher(text):
    return "'"+_plain(text).replace("\\", "\\\\").replace("'", "\\'")+"'"


def export(nodes, edges, fmt):
    """The graph as lines of mermaid, cypher (CREATE nodes, MATCH ... CREATE relationships), graphml or json; values
    masked. Reads nothing: it only formats what graph() returned."""
    if fmt not in FORMATS:
        raise ValueError(f"unknown format {fmt!r} (one of {', '.join(FORMATS)})")
    if fmt == "mermaid":
        yield from mermaid(nodes, edges).splitlines()
    elif fmt == "json":
        yield json.dumps({"nodes": lucy_store.mask(nodes), "edges": lucy_store.mask(edges)}, default=str)
    elif fmt == "cypher":
        for x in nodes:
            label = x["kind"].capitalize() if x["kind"] in KINDS else "Thing"
            yield f"CREATE (:{label} {{id: {_cypher(x['id'])}, label: {_cypher(x['label'])}, kind: {_cypher(x['kind'])}}});"
        for e in edges:
            kind = re.sub(r"\W", "_", _plain(e["rel"] or e["kind"])).upper() or "RELATED"
            kind = kind if kind[0].isalpha() else "R_"+kind
            props = ", ".join(f"{k}: {_cypher(e[k])}" for k in ("status", "text", "source", "created_by") if e.get(k))
            props += (", " if props else "")+f"weight: {float(e['weight'] or 0):g}"
            yield (f"MATCH (a {{id: {_cypher(e['src'])}}}), (b {{id: {_cypher(e['dst'])}}}) "
                   f"CREATE (a)-[:{kind} {{{props}}}]->(b);")
    else:
        from xml.sax.saxutils import escape, quoteattr
        yield '<?xml version="1.0" encoding="UTF-8"?>'
        yield f'<graphml xmlns="{GRAPHML_NS}">'
        for key, what in (("label", "node"), ("kind", "node"), ("rel", "edge"), ("status", "edge"), ("text", "edge"),
                          ("weight", "edge")):
            yield f'  <key id="{what[0]}{key}" for="{what}" attr.name="{key}" attr.type="{"double" if key == "weight" else "string"}"/>'
        yield '  <graph id="mind" edgedefault="directed">'
        for x in nodes:
            yield (f'    <node id={quoteattr(_plain(x["id"]))}><data key="nlabel">{escape(_plain(x["label"]))}</data>'
                   f'<data key="nkind">{escape(_plain(x["kind"]))}</data></node>')
        for e in edges:
            data = "".join(f'<data key="e{k}">{escape(_plain(e[k]))}</data>' for k in ("rel", "status", "text") if e.get(k))
            yield (f'    <edge source={quoteattr(_plain(e["src"]))} target={quoteattr(_plain(e["dst"]))}>{data}'
                   f'<data key="eweight">{float(e["weight"] or 0):g}</data></edge>')
        yield "  </graph>"
        yield "</graphml>"


# -- the live views (<data_dir>/views, under leaf --watch) -------------------------------------------------------------

def write_view(name, text):
    """Write <data_dir>/views/<name> whole (a private 0600 temp file renamed over it), in a private 0700 folder."""
    folder = lucy_config.data_dir()/VIEWS
    lucy_config.private_folder(folder)
    if not lucy_store.private_dir(folder):
        raise PermissionError(f"Expected a private folder for the views: {folder}")
    target, tmp = folder/name, folder/f".{name}.{os.getpid()}.tmp"
    tmp.unlink(missing_ok=True)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, target)
    return target


def graph_view(mind):
    parts = ["# State of mind", "", "What each voice holds now: its top working set and the statements between those "
             f"things (read-only, written by the librarian on mind events). Updated {time.strftime('%H:%M:%S')}.", ""]
    for voice in VOICES:
        nodes, edges = mind.graph(voice)
        parts += [f"## {voice}", ""]
        parts += ["```mermaid", mermaid(nodes, edges), "```", ""] if nodes else ["Nothing held right now.", ""]
    return "\n".join(parts)


def write_graph_view(mind):
    return write_view("mind.md", graph_view(mind))


# -- command line (--mind graph | export; the --mind flag itself is registered with --recall in recall.py) ------------

def add_flags(parser):
    parser.add_argument("--voice", choices=VOICES, help="With --mind graph/export or --thoughts: only this voice")
    parser.add_argument("--around", metavar="NODE", help="With --mind graph/export: this node and its neighbours")
    parser.add_argument("--hops", type=int, metavar="N", help="With --around: how many hops out (default mind.hops)")
    parser.add_argument("--text", action="store_true", help="With --mind graph: the compact statements instead of Mermaid")
    parser.add_argument("--format", choices=FORMATS, default="mermaid", help="With --mind export: the output format")


def wanted(args):
    return bool(getattr(args, "mind", None))


def run_cli(args, out=None):
    """--mind show [lucy|luke] | graph [--voice V] [--around NODE] [--hops N] [--text] | export --format F [--voice V]
    [--around NODE]: read-only and masked. args: the parsed arguments (args.mind the words), or the words alone (Control).
    graph defaults to lucy's working set, export to the whole graph."""
    out = out or sys.stdout
    words = list(args) if isinstance(args, (list, tuple)) else list(getattr(args, "mind", None) or [])
    cmd, rest = (words[0], words[1:]) if words else ("", [])
    if cmd == "show" and len(rest) <= 1 and all(v in VOICES for v in rest):
        return _show(words, out)
    if cmd not in ("graph", "export") or rest:
        print(f"usage: --mind show [{'|'.join(VOICES)}] | graph [--voice lucy|luke] [--around NODE] [--hops N] [--text] | "
              "export --format mermaid|cypher|graphml|json [--voice V] [--around NODE]", file=sys.stderr)
        return 2
    args = args if not isinstance(args, (list, tuple)) else None
    db = read_only()
    if db is None:
        print("no state of mind yet (the librarian keeps it)", file=out)
        return 1
    try:
        mind = Mind(db=db)
        voice, around = getattr(args, "voice", None), getattr(args, "around", None)
        if cmd == "graph" and voice is None and around is None:
            voice = "lucy"
        nodes, edges = mind.graph(voice, around, getattr(args, "hops", None))
        lines = compact(edges) if cmd == "graph" and getattr(args, "text", False) else \
            export(nodes, edges, "mermaid" if cmd == "graph" else getattr(args, "format", None) or "mermaid")
        for line in lines:
            print(line, file=out)
    finally:
        db.close()
    return 0


from lucytop.knowledge.mind.loop import METRIC_ROWS, OPEN_KEY, SPACE_KEY, Loop   # noqa: E402,F401   # last: it needs what is above
