"""Hypothesis testing against trusted evidence (plan 35 T8; design 26 §4.2, design 32 §6 and §16, design 33 §8.1 and
§F.5 `test_hypothesis`).

A hypothesis is an open mind statement (an edge with status `hypothesis`, written by a voice, the model or a task).
- plan(h) -> dict picks ONE read-only check: `facts` (statements with the hypothesis's key, subject relation object,
  where they are: the mind, then the catalog, recipes, docs and memories through knowledge/facts.py) for a core
  relation, or `changes` (the collector's own change rows within `memory.effect_window` after the hypothesis was
  made, naming its subject and object) for an open verb. A check the writer proposed (role `test` or `check`) that is
  not one of those read-only kinds would act on the machine: the plan is a `decision`, and test() files it as a
  `command` action for the owner (once per hypothesis; never run here, no tool, no command, no model).
- test(h, mind) gathers the evidence, then judges it with the grammar (I4): only evidence that may act (a `fact` or
  `confirmed` statement from the collector, an index or the owner: grammar.ACTORS) counts. A trusted match calls
  grammar.confirm and the hypothesis becomes `confirmed`, its source the evidence's and its `evidence` role the stored
  statement's id (`edge:<rowid>`, or the store it was read from). Only a STORED statement whose compact form says the
  same subject, relation and object confirms (seam 3 I1): statements a caller passes in (`extra`) may contradict but
  never confirm, and a `changes` check never makes a statement at all: change rows that name the subject and object
  are only cited (`cited`), the hypothesis stays open. A trusted conflict (the same
  statement negated, or another object of a relation in thought.functional) makes it `contradicted` with
  valid_to = now (I14; ruling Q5: never retired); trusted evidence both ways, or none, leaves it unchanged. Voices,
  the model, tasks and documents agreeing any number of times confirm nothing: their likelihood ratio is 1.
- test_hypotheses(mind) tests the next `mind.hypotest_batch` open hypotheses (a rowid cursor in mind meta, wrapping),
  checking halt() between them: one bounded dreaming step (wired by plan 35 T11).
Everything written is masked; nothing is deleted (I8): a status changes, the row stays."""
import dataclasses
import json
import re
import time

import lucytop.core.config as lucy_config
import lucytop.knowledge.facts as lucy_facts
import lucytop.knowledge.grammar as lucy_grammar
import lucytop.knowledge.mind as lucy_mind

READ_ONLY = ("facts", "changes")   # the only checks run here; any other proposed check is a Decision (security in code)
PROPOSED = ("test", "check")       # roles in which a writer proposes how to test its hypothesis (mind.edge(test=...))
SOURCES = ("tools", "recipes", "docs", "memories")   # where else facts() looks (the mind is read on its own connection)
CURSOR = "hypotest.cursor"         # mind meta: the rowid of the last hypothesis tested
ACTION_SOURCE = "mind:hypotest"
COMMAND_CHARS = lucy_mind.TEST_CHARS   # longest proposed check filed as a Decision
_WORD = re.compile(r"[\w.-]{3,}")


def setting(key):
    return lucy_config.get("mind."+key)


def _row(cur, r):
    return dict(zip([d[0] for d in cur.description], r))


def hypotheses(mind, after=0, limit=None) -> list:
    """Open hypotheses (rowid > after, oldest first): {rowid, src, dst, kind, rel, roles, created_by, ...}."""
    sql = "SELECT rowid, * FROM main.edges WHERE status='hypothesis' AND valid_to IS NULL AND rowid>? ORDER BY rowid"
    cur = mind.db.execute(sql+(" LIMIT ?" if limit else ""), (after, int(limit)) if limit else (after,))
    return [_row(cur, r) for r in cur.fetchall()]


def _rel(h):
    return h.get("rel") or h.get("kind")


def _formal(h):
    return lucy_grammar.parse(h.get("roles") or "")


def plan(h) -> dict:
    """The read-only check for hypothesis h (a row from hypotheses()), or the Decision for a check that would act."""
    st, rel = _formal(h), _rel(h)
    proposed = next((str(st.extra[k]).strip() for k in PROPOSED if st.extra.get(k) not in (None, "")), None)
    if proposed is not None and proposed.casefold() not in READ_ONLY:
        return {"kind": "decision", "read_only": False, "command": lucy_mind.mask(proposed)[:COMMAND_CHARS],
                "read": plan({**h, "roles": ""})}
    # a core relation is always checked against facts: a writer's `test: changes` never weakens it (seam 3 I1)
    kind = "facts" if rel in lucy_grammar.CORE else (proposed.casefold() if proposed else "changes")
    if kind == "facts":
        return {"kind": "facts", "read_only": True, "pattern": {"subj": h["src"], "rel": rel, "obj": h["dst"]}}
    since = float(h.get("valid_from") or 0)
    return {"kind": "changes", "read_only": True, "since": since,
            "until": since+float(lucy_config.get("memory.effect_window")), "subj": h["src"], "obj": h["dst"]}


def _words(text):
    return {w.casefold() for w in _WORD.findall(text or "")}


def _labels(mind, h):
    return mind.label(h["src"]), mind.label(h["dst"])


REF = "evidence"   # the confirmed hypothesis's role naming the stored statement that confirmed it


def evidence(h, mind, check, extra=(), sources=SOURCES) -> list:
    """Stored statements bearing on h (bounded), each with its id in extra[REF]: the mind's open
    edges with h's subject and relation (their source is the row's created_by, never the text's claim), then, for a
    `facts` check, the other sources' (REF: facts:<sources>). The caller's extra ones follow as they are, with no REF: they never confirm. A
    `changes` check's word matches are no statements (see cited). Masked like everything the stores hold."""
    out, rel = [], _rel(h)
    if check["kind"] in READ_ONLY:   # a `changes` check also takes a stored fact that says the same (its relation too)
        rows = mind.db.execute(
            "SELECT rowid, src, dst, roles, status, created_by FROM main.edges WHERE COALESCE(rel, kind)=? AND valid_to IS NULL "
            "AND rowid!=? AND roles IS NOT NULL AND status IN ('fact', 'confirmed') "
            "AND (src=? OR src IN (SELECT id FROM main.nodes WHERE label=? COLLATE NOCASE)) ORDER BY rowid DESC LIMIT ?",
            (rel, h.get("rowid", -1), h["src"], h["src"], int(setting("hypotest_scan")))).fetchall()
        for rowid, src, dst, roles, status, by in rows:
            st = lucy_grammar.parse(roles)
            if st.formal():
                st.subj, st.obj, st.status, st.from_ = src, dst, status, by
                st.extra[REF] = f"edge:{rowid}"
                out.append(st)
    if check["kind"] == "facts":   # the catalog, recipes, docs and memories hold core relations only
        label, _ = _labels(mind, h)
        try:
            got = lucy_facts.find({"subj": label, "rel": rel}, sources=sources)
        except Exception:   # a store that can't be read gives no evidence
            got = []
        for st in got:
            st.extra[REF] = "facts:"+",".join(sources)
        out += got
    return out+[dataclasses.replace(st, extra={k: v for k, v in st.extra.items() if k != REF}) for st in extra]


def cited(h, mind, check) -> list:
    """For a `changes` check: the collector's change rows in the window whose words name both h's subject and object,
    as masked text (at most one). Only cited: word overlap is never a statement, never evidence that confirms."""
    if check["kind"] != "changes":
        return []
    subj, obj = (_words(x) for x in _labels(mind, h))
    rows = mind.state().execute("SELECT label, before, after FROM changes WHERE at>=? AND at<=? ORDER BY at LIMIT ?",
                                (check["since"], check["until"], int(setting("hypotest_scan")))).fetchall()
    for label, before, after in rows:
        seen = _words(f"{label or ''} {before or ''} {after or ''}")
        if subj & seen and obj & seen:
            return [lucy_mind.mask(f"{label}: {after or before or ''}")]
    return []


def _conflict(h, e):
    """True when e (which may act) says otherwise: the same statement negated, or, for a relation in
    thought.functional, another object."""
    same = lambda a, b: (a or "").casefold() == (b or "").casefold()
    if not (same(h.subj, e.subj) and same(h.rel, e.rel)):
        return False
    if same(h.obj, e.obj):
        return bool(h.not_) != bool(e.not_)
    return h.rel in set(lucy_config.get("thought.functional") or []) and not h.not_ and not e.not_


def judge(h, mind, found):
    """(confirming, conflicting) evidence: only statements that may act count (I4)."""
    st = _formal(h)
    label_src, label_dst = _labels(mind, h)
    forms = [lucy_grammar.Statement(text="h", subj=s, rel=_rel(h), obj=d, not_=bool(st.not_), status="hypothesis",
                                    from_=h.get("created_by")) for s, d in ((h["src"], h["dst"]), (label_src, label_dst))]
    yes, no = [], []
    for e in found:
        if not lucy_grammar.may_act(e):
            continue
        if e.extra.get(REF) and any(lucy_grammar.confirm(f, e).status == "confirmed" for f in forms):
            yes.append(e)
        elif any(_conflict(f, e) for f in forms):
            no.append(e)
    return yes, no


def _rewrite(mind, h, status, by, now, close=False, ref=None):
    """The hypothesis row's new status (and source), its statement re-rendered and masked (ref: the confirming
    statement's id, kept as its REF role); closed when close."""
    old = _formal(h)
    st = lucy_mind.statement(mind.label(h["src"]), _rel(h), mind.label(h["dst"]), from_=by, status=status,
                             conf=None if h.get("confidence") in (None, 1.0) else round(float(h["confidence"]), 3),
                             **{k: getattr(old, k) for k in lucy_mind.ROLES}, test=old.extra.get(lucy_mind.TEST))
    if ref:
        st.extra[REF] = ref
    sql = "UPDATE main.edges SET status=?, created_by=?, text=?, roles=?"+(", valid_to=MAX(?, valid_from)" if close else "")
    args = [status, by, lucy_mind.mask(st.text), lucy_mind.mask(lucy_grammar.render(st))]+([now] if close else [])
    return mind.db.execute(sql+" WHERE rowid=? AND status='hypothesis' AND valid_to IS NULL",
                           args+[h["rowid"]]).rowcount == 1


def _decide(mind, h, check):
    """The command action for a check that would act: filed once per hypothesis, never run."""
    import lucytop.plane.actions as lucy_actions
    key = f"{h['src']} {h['kind']} {h['dst']}"
    state = mind.state()
    got = state.execute("SELECT id FROM actions WHERE source=? AND json_extract(payload, '$.hypothesis')=? ORDER BY id LIMIT 1",
                        (ACTION_SOURCE, lucy_mind.mask(key))).fetchone()
    if got:
        return got[0]
    return lucy_actions.propose(state, "command", f"test hypothesis: {check['command']}"[:120], "spends", ACTION_SOURCE,
                                {"command": check["command"], "hypothesis": key, "statement": h.get("text") or "",
                                 "why": "a proposed test of a hypothesis that would act on the machine: the owner decides"})


def test(h, mind, *, extra=(), now=None, sources=SOURCES) -> dict:
    """Test hypothesis h (see the module doc): {"verdict": confirmed|contradicted|unchanged|decision, "plan",
    "evidence" (texts), "cited" (change rows a `changes` check found: never a confirmation), "action" (the Decision's
    id, for an acting check)}."""
    now = mind.clock() if now is None else float(now)
    check, action = plan(h), None
    if check["kind"] == "decision":
        action = _decide(mind, h, check)
        check = {**check["read"], "decision": check["command"]}
    yes, no = judge(h, mind, evidence(h, mind, check, extra, sources))
    out = {"plan": check, "action": action, "evidence": [lucy_mind.mask(e.text) for e in yes+no][:5], "verdict": "unchanged",
           "cited": cited(h, mind, check)}
    if yes and not no:
        if _rewrite(mind, h, "confirmed", lucy_mind.mask(yes[0].from_), now, ref=lucy_mind.mask(yes[0].extra[REF])):   # judge() confirmed it (grammar.confirm)
            out["verdict"] = "confirmed"
    elif no and not yes:
        if _rewrite(mind, h, "contradicted", h.get("created_by"), now, close=True):
            out["verdict"] = "contradicted"
    if out["verdict"] == "unchanged" and action is not None:
        out["verdict"] = "decision"
    return out


def test_hypotheses(mind, now=None, halt=None, extra=()) -> dict:
    """One bounded step: test the next mind.hypotest_batch open hypotheses after the cursor (wrapping to the oldest),
    stopping between them when halt() says so. {"tested", "ids", "confirmed", "contradicted", "decisions"}."""
    out = {"tested": 0, "ids": [], "confirmed": 0, "contradicted": 0, "decisions": 0}
    most = max(0, int(setting("hypotest_batch")))
    row = mind.db.execute("SELECT value FROM meta WHERE key=?", (CURSOR,)).fetchone()
    after = int(json.loads(row[0])) if row else 0
    batch = hypotheses(mind, after, most) if most else []
    if len(batch) < most and after:
        batch += [h for h in hypotheses(mind, 0, most-len(batch)) if h["rowid"] <= after]
    for h in batch:
        if halt is not None and halt():
            break
        got = test(h, mind, extra=extra, now=now)
        out["tested"] += 1
        out["ids"].append(h["rowid"])
        key = {"confirmed": "confirmed", "contradicted": "contradicted", "decision": "decisions"}.get(got["verdict"])
        if key:
            out[key] += 1
        mind.db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)", (CURSOR, json.dumps(h["rowid"])))
    return out
