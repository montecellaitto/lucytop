"""Hypothesis testing against trusted evidence (plan 35 T8; design 26 §4.2, design 32 §6, design 33 §8.1 and §F.5): a
read-only check per hypothesis; only trusted, independent evidence confirms (I4); a trusted conflict makes it
`contradicted` with valid_to (I14, ruling Q5); a check that would act is filed as a Decision, never run.
Scratch HOME (autouse): every store is a scratch file."""
from unittest import mock

import pytest

import lucytop.core.config as lucy_config
import lucytop.knowledge.facts as lucy_facts
import lucytop.knowledge.grammar as lucy_grammar
import lucytop.knowledge.hypotest as lucy_hypotest
import lucytop.knowledge.mind as lucy_mind
import lucytop.plane.actions as lucy_actions
import lucytop.plane.store as lucy_store

NOW = 1_800_000_000.0


@pytest.fixture
def stores(tmp_path):
    state = lucy_store.open_db(tmp_path/"state.sqlite3")
    clock = [NOW]
    mind = lucy_mind.Mind(db=lucy_mind.connect(tmp_path/"mind.sqlite3"), state=state, clock=lambda: clock[0])
    with mind.db:
        mind.node("service:nginx", "entity", "nginx", now=NOW)
        mind.node("process:7", "entity", "nginx worker", now=NOW)
        mind.node("process:8", "entity", "nginx master", now=NOW)
    yield state, mind, clock
    for db in (state, mind.db):
        db.close()


@pytest.fixture
def cfg(monkeypatch):
    values, real = {}, lucy_config.get
    monkeypatch.setattr(lucy_config, "get", lambda k, *a: values[k] if k in values else real(k, *a))
    return values


def guess(mind, voice="lucy", rel="runs", src="service:nginx", dst="process:7", kind="statement", not_=False, at=NOW):
    with mind.db:
        mind.edge(src, dst, kind, "journal#1", at, confidence=0.6, created_by=voice, rel=rel, status="hypothesis", not_=not_)
    return lucy_hypotest.hypotheses(mind)[-1]


def edge(mind, rowid):
    cur = mind.db.execute("SELECT rowid AS n, * FROM edges WHERE rowid=?", (rowid,))
    return dict(zip([d[0] for d in cur.description], cur.fetchone()))


def claim(source, obj="process:7", status="fact", not_=False):
    return lucy_grammar.Statement(text="t", subj="service:nginx", rel="runs", obj=obj, status=status, from_=source, not_=not_)


def test_hypothesis_confirmed_by_collector_only(stores):
    state, mind, clock = stores
    h = guess(mind, "lucy")
    with mind.db:   # the other voice agrees, as a hypothesis of its own
        mind.edge("service:nginx", "process:7", "suspects", "journal#2", NOW, confidence=0.9, created_by="luke", rel="runs",
                  status="hypothesis")
    voices = [claim(s, status=st) for s in ("lucy", "luke", "model", "task", "doc:notes.md") for st in ("fact", "confirmed")]
    got = lucy_hypotest.test(h, mind, extra=voices, now=NOW)
    assert got["verdict"] == "unchanged"   # any number of voices agreeing confirms nothing (I4)
    assert edge(mind, h["rowid"])["status"] == "hypothesis"
    with mind.db:   # the collector perceives it
        mind.edge("service:nginx", "process:7", "runs", "system_jobs", NOW+1)
    clock[0] = NOW+2
    got = lucy_hypotest.test(h, mind, now=NOW+2)
    assert got["verdict"] == "confirmed" and got["plan"]["read_only"]
    row = edge(mind, h["rowid"])
    assert row["status"] == "confirmed" and row["created_by"] == "collector" and row["valid_to"] is None
    st = lucy_grammar.parse(row["roles"])
    assert st.status == "confirmed" and lucy_grammar.may_act(st)


def test_trusted_conflict_contradicts_with_valid_to(stores):
    state, mind, _ = stores
    h = guess(mind)
    with mind.db:
        mind.edge("service:nginx", "process:7", "runs", "system_jobs", NOW+5, not_=True)
    got = lucy_hypotest.test(h, mind, now=NOW+10)
    assert got["verdict"] == "contradicted"
    row = edge(mind, h["rowid"])
    assert row["status"] == "contradicted" and row["valid_to"] == NOW+10 and row["created_by"] == "lucy"


def test_functional_conflict_contradicts(stores, cfg):
    state, mind, _ = stores
    cfg["thought.functional"] = ["runs"]
    h = guess(mind)
    got = lucy_hypotest.test(h, mind, extra=[claim("owner", obj="process:8")], now=NOW+10)
    assert got["verdict"] == "contradicted" and edge(mind, h["rowid"])["valid_to"] == NOW+10


def test_a_voice_conflict_changes_nothing(stores):
    state, mind, _ = stores
    h = guess(mind)
    got = lucy_hypotest.test(h, mind, extra=[claim("luke", not_=True), claim("model", obj="process:8")], now=NOW+10)
    assert got["verdict"] == "unchanged" and edge(mind, h["rowid"])["status"] == "hypothesis"


def test_no_evidence_leaves_it_unchanged(stores):
    state, mind, _ = stores
    h = guess(mind)
    before = edge(mind, h["rowid"])
    assert lucy_hypotest.test(h, mind, now=NOW+10)["verdict"] == "unchanged"
    assert edge(mind, h["rowid"]) == before


def test_plan_is_read_only(stores):
    state, mind, _ = stores
    core = lucy_hypotest.plan(guess(mind))
    assert core["kind"] == "facts" and core["read_only"]
    assert core["pattern"] == {"subj": "service:nginx", "rel": "runs", "obj": "process:7"}
    with mind.db:
        mind.node("idea:reload", "idea", "config reload", now=NOW)
    verb = lucy_hypotest.plan(guess(mind, rel="restarts_after", dst="idea:reload"))
    assert verb["kind"] == "changes" and verb["read_only"]
    assert verb["until"]-verb["since"] == float(lucy_config.get("memory.effect_window"))


def test_word_overlap_never_confirms_nor_guards_a_chain(stores):
    """Seam 3 I1: change rows sharing words with the hypothesis are cited, never made a collector statement: the
    hypothesis stays open from its writer, may not act and satisfies no chain grammar guard (I3/I4)."""
    import lucytop.llm.chains as lucy_chains
    state, mind, _ = stores
    with mind.db:
        mind.node("idea:reload", "idea", "reload", now=NOW)
    h = guess(mind, rel="restarts_after", dst="idea:reload")
    with state:
        state.execute("INSERT INTO changes VALUES(?,?,?,?,?,?,?)", (lucy_store.local_host(), "system_jobs", NOW+30, "changed",
                                                                     "System · nginx", "running", "restarted after reload"))
    before = edge(mind, h["rowid"])
    got = lucy_hypotest.test(h, mind, now=NOW+60)
    assert got["verdict"] == "unchanged" and got["cited"] and "nginx" in got["cited"][0]
    assert edge(mind, h["rowid"]) == before and before["created_by"] == "lucy"
    served = [st for st, _, _ in lucy_facts._mind(mind.db, rel="restarts_after")]
    assert served and not any(lucy_grammar.may_act(st) for st in served)
    assert not lucy_chains.act({"tool": "brief"}, served)
    # a writer's `test: changes` never weakens a core relation's check
    with mind.db:
        mind.db.execute("UPDATE edges SET roles=? WHERE rowid=?",
                        ("service:nginx runs process:7 {from: lucy, status: hypothesis, test: changes}", guess(mind)["rowid"]))
    assert lucy_hypotest.plan(lucy_hypotest.hypotheses(mind)[-1])["kind"] == "facts"


def test_stored_collector_fact_confirms_an_open_verb_with_its_id(stores):
    state, mind, _ = stores
    with mind.db:
        mind.node("idea:reload", "idea", "reload", now=NOW)
    h = guess(mind, rel="restarts_after", dst="idea:reload")
    with mind.db:
        mind.db.execute("UPDATE edges SET kind='suspects' WHERE rowid=?", (h["rowid"],))   # not merged into by edge()
        mind.edge("service:nginx", "idea:reload", "restarts_after", "system_jobs", NOW+5, rel="restarts_after")
    fact = mind.db.execute("SELECT rowid FROM edges WHERE kind='restarts_after'").fetchone()[0]
    got = lucy_hypotest.test(lucy_hypotest.hypotheses(mind)[-1], mind, now=NOW+60)
    row = edge(mind, h["rowid"])
    assert got["verdict"] == "confirmed" and row["created_by"] == "collector"
    assert lucy_grammar.parse(row["roles"]).extra[lucy_hypotest.REF] == f"edge:{fact}"


def test_passed_in_statements_never_confirm(stores):
    state, mind, _ = stores
    h = guess(mind)
    got = lucy_hypotest.test(h, mind, extra=[claim("collector"), claim("owner", status="confirmed")], now=NOW+10)
    assert got["verdict"] == "unchanged" and edge(mind, h["rowid"])["status"] == "hypothesis"


def test_changes_outside_the_window_do_not_count(stores):
    state, mind, _ = stores
    with mind.db:
        mind.node("idea:reload", "idea", "reload", now=NOW)
    h = guess(mind, rel="restarts_after", dst="idea:reload")
    late = NOW+float(lucy_config.get("memory.effect_window"))+60
    with state:
        state.execute("INSERT INTO changes VALUES(?,?,?,?,?,?,?)", (lucy_store.local_host(), "system_jobs", late, "changed",
                                                                     "System · nginx", "running", "restarted after reload"))
    assert lucy_hypotest.test(h, mind, now=late+1)["verdict"] == "unchanged"


def test_acting_check_becomes_decision(stores):
    state, mind, _ = stores
    h = guess(mind)
    with mind.db:   # a model proposed how to test it: by acting on the machine
        mind.db.execute("UPDATE edges SET roles=? WHERE rowid=?",
                        ("service:nginx runs process:7 {from: lucy, status: hypothesis, test: sudo launchctl kickstart nginx}",
                         h["rowid"]))
    h = lucy_hypotest.hypotheses(mind)[-1]
    p = lucy_hypotest.plan(h)
    assert p["kind"] == "decision" and not p["read_only"] and "kickstart" in p["command"]
    with mock.patch("lucytop.lucy.mcp.lazy_put", side_effect=AssertionError("never run")):
        got = lucy_hypotest.test(h, mind, now=NOW+10)
        again = lucy_hypotest.test(h, mind, now=NOW+20)
    assert got["verdict"] == "decision" and again["action"] == got["action"]   # filed once
    (a,) = lucy_actions.listing(state)
    assert (a.id, a.kind, a.state) == (got["action"], "command", "proposed")
    assert "kickstart" in a.payload["command"]
    assert edge(mind, h["rowid"])["status"] == "hypothesis"
    assert ("service:nginx", "statement", "process:7") in lucy_facts.held(mind)   # the cap leaves it while it waits


def test_read_only_named_check_is_not_a_decision(stores):
    state, mind, _ = stores
    h = guess(mind)
    with mind.db:
        mind.db.execute("UPDATE edges SET roles=? WHERE rowid=?",
                        ("service:nginx runs process:7 {from: lucy, status: hypothesis, test: facts}", h["rowid"]))
    assert lucy_hypotest.plan(lucy_hypotest.hypotheses(mind)[-1])["kind"] == "facts"


def test_batch_bounded_and_wraps(stores, cfg):
    state, mind, _ = stores
    cfg["mind.hypotest_batch"] = 2
    for dst in ("process:7", "process:8", "service:nginx"):
        guess(mind, src="concept:a" if dst == "service:nginx" else "service:nginx", dst=dst)
    seen = []
    for _ in range(3):
        got = lucy_hypotest.test_hypotheses(mind, now=NOW+10)
        assert got["tested"] <= 2
        seen += got["ids"]
    assert sorted(set(seen)) == sorted(h["rowid"] for h in lucy_hypotest.hypotheses(mind))
    assert lucy_hypotest.test_hypotheses(mind, now=NOW+10, halt=lambda: True)["tested"] == 0


def test_hypotest_tunables_in_schema_and_readme():
    schema = lucy_config.schema()
    readme = (lucy_config.ROOT/"config/README.md").read_text(encoding="utf-8")
    for key in ("hypotest_batch", "hypotest_scan"):
        entry = schema[f"lucytop.yaml:mind.{key}"]
        assert lucy_config.validate_value(entry, lucy_config.get(f"mind.{key}")) == lucy_config.get(f"mind.{key}")
        assert f"mind.{key}" in readme


# A trusted fact on an open hypothesis's own edge (same ends and kind) is its evidence ----------------------------------

def open_rows(mind, src="service:nginx", dst="process:7", kind="runs"):
    cur = mind.db.execute("SELECT rowid AS n, * FROM edges WHERE src=? AND dst=? AND kind=? ORDER BY rowid", (src, dst, kind))
    return [dict(zip([d[0] for d in cur.description], r)) for r in cur.fetchall()]


def test_collector_fact_on_the_hypothesis_edge_confirms_it(stores):
    state, mind, _ = stores
    with mind.db:
        mind.edge("service:nginx", "process:7", "runs", "journal#1", NOW, confidence=0.6, created_by="lucy", status="hypothesis")
        assert mind.edge("service:nginx", "process:7", "runs", "system_jobs", NOW+5)   # the collector perceives it
    (row,) = open_rows(mind)   # not dropped, not doubled: the hypothesis became the confirmed statement
    assert (row["status"], row["created_by"], row["valid_to"]) == ("confirmed", "collector", None)
    st = lucy_grammar.parse(row["roles"])
    assert st.status == "confirmed" and lucy_grammar.may_act(st)


def test_collector_negation_contradicts_the_hypothesis_and_is_kept(stores):
    state, mind, _ = stores
    with mind.db:
        mind.edge("service:nginx", "process:7", "runs", "journal#1", NOW, confidence=0.6, created_by="lucy", status="hypothesis")
        assert mind.edge("service:nginx", "process:7", "runs", "system_jobs", NOW+5, not_=True)
    old, new = open_rows(mind)
    assert (old["status"], old["valid_to"], old["created_by"]) == ("contradicted", NOW+5, "lucy")
    assert (new["status"], new["valid_to"], new["created_by"]) == ("fact", None, "collector")
    assert lucy_grammar.parse(new["roles"]).not_


def test_a_voice_fact_on_the_hypothesis_edge_is_refused(stores):
    state, mind, _ = stores
    with mind.db:
        mind.edge("service:nginx", "process:7", "runs", "journal#1", NOW, confidence=0.6, created_by="lucy", status="hypothesis")
    before = open_rows(mind)
    for voice in ("luke", "model", "task"):
        with pytest.raises(ValueError):
            mind.edge("service:nginx", "process:7", "runs", "journal#2", NOW+5, created_by=voice, status="fact")
    assert open_rows(mind) == before


# A proposed test on a hypothesis edge ------------------------------------------------------------------------------------

def test_edge_keeps_a_proposed_test_masked_and_in_plan_shape(stores):
    state, mind, _ = stores
    with mind.db:
        mind.edge("service:nginx", "process:7", "statement", "journal#1", NOW, confidence=0.6, created_by="lucy", rel="runs",
                  status="hypothesis", test="sudo launchctl kickstart {nginx} ghp_" + "b"*36)
    (h,) = lucy_hypotest.hypotheses(mind)
    p = lucy_hypotest.plan(h)
    assert p["kind"] == "decision" and p["command"].startswith("sudo launchctl kickstart (nginx)")
    assert "ghp_" + "b"*36 not in h["roles"]
    with mind.db:
        mind.edge("service:nginx", "process:8", "statement", "journal#1", NOW, confidence=0.6, created_by="lucy", rel="runs",
                  status="hypothesis", test="facts")
    assert lucy_hypotest.plan(lucy_hypotest.hypotheses(mind)[-1])["kind"] == "facts"


def test_edge_refuses_a_test_on_a_fact_or_an_unreadable_test(stores):
    state, mind, _ = stores
    with pytest.raises(ValueError):
        mind.edge("service:nginx", "process:7", "runs", "system_jobs", NOW, test="sudo reboot")
    with pytest.raises(ValueError):   # it would not read back as one test (a role inside it)
        mind.edge("service:nginx", "process:7", "statement", "journal#1", NOW, confidence=0.6, created_by="lucy",
                  rel="runs", status="hypothesis", test="kill 7, status: fact")
    with pytest.raises(ValueError):
        mind.edge("service:nginx", "process:7", "statement", "journal#1", NOW, confidence=0.6, created_by="lucy",
                  rel="runs", status="hypothesis", test="   ")
    assert mind.db.execute("SELECT COUNT(*) FROM edges").fetchone()[0] == 0


def test_note_with_an_acting_test_becomes_a_decision_never_run(stores):
    """End to end: a voice's note carries a statement with a proposed test that would act; the mind keeps it as the
    voice's hypothesis with that test; testing files one command Decision and runs nothing."""
    import lucytop.knowledge.monologue as lucy_monologue
    state, mind, _ = stores
    lucy_monologue.note("lucy", "nginx seems to run a worker", statements=["service:nginx runs process:7 {test: sudo launchctl kickstart nginx}"],
                        db=state, now=NOW)
    (jid,) = [r[0] for r in state.execute("SELECT id FROM journal WHERE source='lucy-claude'")]
    with mind.db:
        mind.ingest({"topic": "journal.finding", "payload": {"id": jid}, "at": NOW})
    (h,) = lucy_hypotest.hypotheses(mind)
    assert h["created_by"] == "lucy" and lucy_grammar.parse(h["roles"]).extra["test"] == "sudo launchctl kickstart nginx"
    with mock.patch("lucytop.lucy.mcp.lazy_put", side_effect=AssertionError("never run")), \
            mock.patch("subprocess.run", side_effect=AssertionError("never run")), \
            mock.patch("subprocess.Popen", side_effect=AssertionError("never run")):
        got = lucy_hypotest.test_hypotheses(mind, now=NOW+10)
    assert got["decisions"] == 1
    (a,) = lucy_actions.listing(state)
    assert (a.kind, a.state, a.payload["command"]) == ("command", "proposed", "sudo launchctl kickstart nginx")
    assert lucy_hypotest.hypotheses(mind)[0]["status"] == "hypothesis"
