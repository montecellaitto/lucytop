"""Mind signals and the need-curve log (plan 46 T1): each signal on a seeded store, too little history, the need-curve fit
recovering ACT-R's d, and the log bounded and pruned; plan 46 T4e's two read-only measures (agreement rate over the
newest owner threads, confidence calibration against act outcomes) and their flag line. Scratch stores in tmp_path;
no model, no librarian."""
import collections
import json

import numpy as np
import pytest

import lucytop.core.config as lucy_config
import lucytop.knowledge.mind as lucy_mind
import lucytop.knowledge.monologue as lucy_monologue
import lucytop.knowledge.recall as lucy_recall
import lucytop.knowledge.selfmod as lucy_selfmod
import lucytop.knowledge.signals as lucy_signals
import lucytop.plane.journal as lucy_journal
import lucytop.plane.store as lucy_store

NOW = 1_800_000_000.0
DAY = 86400.0


@pytest.fixture
def cfg(monkeypatch):
    values, real = {"signals.min_samples": 4}, lucy_config.get
    monkeypatch.setattr(lucy_config, "get", lambda k, *a: values[k] if k in values else real(k, *a))
    return values


@pytest.fixture
def stores(tmp_path, cfg, monkeypatch):
    state, mind = lucy_store.open_db(tmp_path/"state.sqlite3"), lucy_mind.connect(tmp_path/"world.sqlite3")
    lucy_signals.ensure(mind)
    monkeypatch.setattr(lucy_recall, "LATENCIES", collections.deque([(NOW-10, ms) for ms in (10, 20, 30, 40)]))
    monkeypatch.setattr(lucy_signals, "TICKS", collections.deque([(NOW-10, ms) for ms in (1, 2, 3, 50)]))
    monkeypatch.setattr(lucy_signals, "_queue", collections.deque(maxlen=lucy_signals.QUEUE_MAX))
    yield state, mind
    state.close()
    mind.close()


def mem(state, id, text, *, status="active", uses=0, last=None, created=NOW-DAY*5, maturity="unverified", sources=()):
    state.execute("INSERT INTO main.memories(id, text, form, hard, pinned, explicit, strength, half_life, uses, successes, "
                  "failures, maturity, status, sources, created, last_used, history, hints, confidence) "
                  "VALUES(?,?,'episode',0,0,0,1,30,?,0,0,?,?,?,?,?,'[]','{}',?)",
                  (id, text, uses, maturity, status, json.dumps(list(sources)), created, last, .9 if maturity == "established" else None))


def need(mind, ref, at, used):
    mind.execute("INSERT INTO need_curve(at, voice, ref, rank, age, uses, spacing, used) VALUES(?,?,?,0,1,0,NULL,?)",
                 (at, "lucy", ref, int(used)))


def threads(state, agreed, at=NOW-100):
    """Ended owner threads, oldest first: True agreed by a voice, "owner" settled by the owner, False no agreement."""
    with state:
        for i, a in enumerate(agreed):
            topic, by = ("chat.ended", None) if a is False else ("chat.agreed", "owner" if a == "owner" else "luke")
            state.execute("INSERT INTO events(at, topic, source, payload) VALUES(?, ?, 'lucytop', ?)",
                          (at+i, topic, json.dumps({"thread": 1000+i, "plan": "p", **({"by": by} if by else {})})))


def turns(state, said, at=NOW-3600):
    """Voice turns as the hooks write them: each (voice, acts ok list, confidence said or None), oldest first."""
    for i, (voice, acts, conf) in enumerate(said):
        for ok in acts:
            lucy_monologue.act(voice, "Bash", "ls", ok, None if ok else "exit 1", db=state, now=at+i*10)
        line, extra = lucy_monologue.inner("Done." + (f"\nconfidence: {conf}" if conf else ""))
        lucy_monologue.note(voice, line, db=state, now=at+i*10+5, extra=extra)


def seed(state, mind):
    with state:
        for i in range(1, 5):   # gists: g1 used by its counter, g2 by a used recall; established e1..e4
            mem(state, f"g{i}", f"gist {i}", sources=["doc:stacks/p.md"], uses=int(i == 1), last=NOW-4*DAY if i == 1 else None)
            mem(state, f"e{i}", f"est {i}", maturity="established", uses=3 if i == 1 else 0, last=NOW-3600 if i == 1 else None)
            mem(state, f"a{i}", f"old {i}", status="archived", last=NOW-2*DAY)
            state.execute("INSERT INTO tasks(id, name, state, created, error) VALUES(?, 'log_summary', 'skipped', ?, ?)",
                          (f"t{i}", NOW-DAY/2, "unchanged input (not novel)"))
            state.execute("INSERT INTO actions(kind, state, decided_at) VALUES('memory', ?, ?)",
                          ("rejected" if i == 1 else "approved", NOW-100))
            state.execute("INSERT INTO events(at, topic, source, payload) VALUES(?, 'mind.now', 'librarian', ?)",
                          (NOW-100+10*(i-1) if i < 4 else NOW-10, json.dumps({"voice": "lucy", "what": "ABAC"[i-1]})))
            state.execute("INSERT INTO events(at, topic, source, payload) VALUES(?, 'mind.surprise', 'librarian', ?)",
                          (NOW-50, json.dumps({"wake": True, "stream": f"changes:j{i}"})))   # 4 machine surprises raised to wake
        for at, topic, payload in [(NOW-60, "mind.surprise", {"voice": "lucy", "why": "missed"}),   # a missed anticipation: no wake
                                   (NOW-2*DAY, "mind.surprise", {"wake": True}),                     # before the window
                                   (NOW-40, "initiative.nudge", {"voice": "Lucy", "event": "mind.surprise"}),
                                   (NOW-30, "initiative.nudge", {"voice": "Luke", "event": "mind.surprise"}),
                                   (NOW-20, "initiative.nudge", {"voice": "Luke", "event": "stream.owner"}),   # the owner woke it
                                   (NOW-900, "mind.forecast", {"stream": "metric:disk:used", "at": NOW-900, "lead": 3600}),
                                   (NOW-800, "mind.forecast", {"stream": "metric:cpu:load", "at": NOW-800, "lead": 600}),
                                   (NOW-700, "mind.forecast", {"stream": "metric:gpu:used", "at": NOW-700, "lead": 600}),
                                   (NOW-600, "mind.forecast", {"stream": "metric:net:in", "at": NOW-600, "lead": 600}),
                                   (NOW-100, "mind.forecast_hit", {"stream": "metric:disk:used", "made": NOW-900, "lead": 800}),
                                   (NOW-90, "mind.forecast_hit", {"stream": "metric:gpu:used", "made": NOW-700, "lead": 610})]:
            state.execute("INSERT INTO events(at, topic, source, payload) VALUES(?, ?, 'librarian', ?)", (at, topic, json.dumps(payload)))
        mem(state, "n1", "old 1", created=NOW-DAY)      # a1 re-created
        mem(state, "d1", "est 1")                       # a near-duplicate
        state.execute("INSERT INTO main.memory_links(src, dst, kind, weight, at) VALUES('n1', 'e1', 'contradicts', 1, ?)", (NOW-DAY,))
        state.execute("INSERT INTO main.memory_links(src, dst, kind, weight, at) VALUES('n1', 'e2', 'contradicts', 1, ?)", (NOW-40*DAY,))
        state.execute("INSERT INTO meta VALUES(?, ?)", (lucy_signals.SKIP_AUDIT, json.dumps({"t1": True, "t2": False, "t3": False, "t4": False})))
    import lucytop.knowledge.mind.carry as lucy_carry
    with state:
        for id in ("e1", "g1", "g2", "g3"):   # what is in mind is an idea
            lucy_carry.one(state, id)
    with mind:
        mind.execute("INSERT INTO meta VALUES('anticipated.lucy', ?)", (json.dumps({"made": 10, "used": 3}),))
        for n in ("memory:e1", "memory:g1", "memory:g2", "memory:g3"):
            mind.execute("INSERT INTO activation(voice, node, a, t) VALUES('lucy', ?, 1, ?)", (n, NOW))
        for i, status in enumerate(("confirmed", "confirmed", "contradicted", "contradicted")):
            mind.execute("INSERT INTO main.edges(src, dst, kind, weight, source, confidence, valid_from, valid_to, status) "
                         "VALUES(?, 'b', 'runs', 1, 'stack:models/owner.md', 0.9, ?, ?, ?)",   # a voice's model of the owner
                         (f"s{i}", NOW-DAY, NOW-DAY if status == "contradicted" else None, status))
        for i in range(4):
            need(mind, f"doc:x{i}", NOW-7200, i == 0)
        need(mind, "memory:g2", NOW-2*DAY, True)
        need(mind, "memory:a2", NOW-2*DAY, True)
    threads(state, [True, True, "owner", False, True])   # 3 of 5 ended threads agreed by the voices
    growth(state)


def growth(state):
    """Doc 51 mechanism 14's evidence. A norm window before the day: cpu load 10, 20, 30 an hour (mean 20, p10-p90 12-28)
    and two procs readings of one change each; the day: load 36 and 20 (errors 1, 0), procs readings of 3 and 1 changes
    (2, 0). Four settled wakes: lucy acts after hers, the owner speaks after luke's first, the other two are false. Four
    Decisions filed, two approved (a row born decided is not filed)."""
    import lucytop.knowledge.outcomes as lucy_outcomes
    host = lucy_store.local_host()
    lucy_outcomes.ensure(state)
    with state:
        for at, v in [(NOW-3*DAY, 10), (NOW-3*DAY+3600, 20), (NOW-3*DAY+7200, 30), (NOW-7200, 36), (NOW-3600, 20)]:
            state.execute("INSERT INTO metrics VALUES(?, 'cpu', 'load', ?, ?, ?, ?)", (host, int(at//60), v, v, v))
        for at, n in [(NOW-3*DAY, 1), (NOW-3*DAY+60, 1), (NOW-3000, 3), (NOW-2000, 1)]:
            state.execute("INSERT INTO history VALUES(?, 'procs', ?, 'h', '[]', '{}')", (host, at))
            state.executemany("INSERT INTO changes VALUES(?, 'procs', ?, 'changed', ?, '', '')", [(host, at, f"r{i}") for i in range(n)])
        for at, voice in [(NOW-7200, "lucy"), (NOW-6000, "luke"), (NOW-5000, "luke"), (NOW-4000, "lucy")]:
            state.execute("INSERT INTO events(at, topic, source, payload) VALUES(?, 'initiative.nudge', ?, ?)",
                          (at, voice, json.dumps({"voice": voice.capitalize(), "event": "idea.strong"})))
        state.execute("INSERT INTO outcomes(at, kind, act, who, ref, state) VALUES(?, 'tool', 'note', 'lucy', 'journal:1', 'open')", (NOW-7100,))
        lucy_journal.record_now(state, "user", "finding", "fine", refs={"from": "owner", "monologue": "stream"}, at=NOW-4900)
        for kind, st, decided in [("tool", "approved", NOW-500), ("tool", "rejected", NOW-500), ("draft", "done", NOW-400),
                                  ("draft", "proposed", None), ("tool", "done", NOW-300)]:
            state.execute("INSERT INTO actions(kind, state, created, decided_at) VALUES(?, ?, ?, ?)",
                          (kind, st, NOW-300 if decided == NOW-300 else NOW-600, decided))
    turns(state, [("lucy", [True], "high"), ("lucy", [False], "0.9"), ("lucy", [], "low"), ("lucy", [True], "low"),
                  ("lucy", [True, True], "medium"), ("luke", [True], None)])   # 4 with a confidence and an outcome


SEEDED = [   # (signal, value, n, ok against its target; None: no target and no baseline yet)
    ("anticipation_hit", 0.3, 10, True), ("working_set_hit", 0.25, 4, False), ("reuse", 0.1, 10, None),
    ("near_duplicate_share", 0.1, 10, False), ("singleton_share", 1.0, 10, False), ("owner_corrections", 1, 4, None),
    ("recall_p95_ms", 40, 4, True), ("tick_p95_ms", 50, 4, True), ("recall_usefulness", 0.25, 4, False),
    ("resurrection", 0.5, 4, False), ("gist_adoption", 0.5, 4, True), ("hypothesis_calibration", 0.4, 4, False),
    ("established_contradictions", 0.25, 4, False), ("false_skips", 0.25, 4, False),
    ("focus_flicker", round(1/24, 4), 4, True), ("agreement_rate", 0.6, 5, True),
    ("confidence_calibration", 0.475, 4, False), ("model_mismatch", 0.5, 4, False),
    ("surprise_wakes", 2, 4, None),   # doc 51: 2 turns woken by a machine surprise of 4 raised to wake; a count, never judged
    ("forecast_hits", 0.5, 4, None),
    # doc 51 mechanism 14 (growth()): read-only, no target
    ("prediction_error", 0.75, 4, None), ("handled_without_voice", 0.0, 4, None), ("false_wakes", 0.5, 4, None),
    ("proposals_accepted", 0.5, 4, None)]  # doc 51 mechanism 13: two of four forecasts hit with lead time   # bins: 0.9 (two, half right) 0.4·2, low 0.25 right 0.75, medium 0.65 right 0.35


@pytest.mark.parametrize("name, value, n, ok", SEEDED)
def test_each_signal_on_a_seeded_store(stores, name, value, n, ok):
    state, mind = stores
    seed(state, mind)
    got = lucy_signals.compute(NOW, state=state, mind_db=mind, names=(name,))[name]
    assert (got["value"], got["n"], got["ok"]) == (pytest.approx(value), n, ok)
    assert got["reason"] == lucy_signals.NO_HISTORY and got["baseline"] is None
    assert set(SEEDED_NAMES) == set(lucy_signals.NAMES)
    # self-tuning's new samples since a change: only rows stamped in [since, now], never compute()'s running totals
    since = {"near_duplicate_share": 1, "singleton_share": 1, "reuse": 1, "established_contradictions": 1,
             "anticipation_hit": 1, "working_set_hit": 1, "recall_usefulness": 4, "tick_p95_ms": 4,
             "agreement_rate": 5, "confidence_calibration": 4}.get(name, 0)
    assert lucy_signals.samples((name,), NOW-1.5*DAY, NOW, state, mind) == {name: since}   # 4 rows of one recall: 1 turn
    if name == "reuse":   # a new memory's last_used is its created: not a use
        with state:
            mem(state, "fresh", "just made", created=NOW-DAY, last=NOW-DAY)
        assert lucy_signals.samples((name,), NOW-1.5*DAY, NOW, state, mind) == {name: 1}
    assert lucy_signals.samples((name,), NOW, NOW+60, state, mind) == {name: 0}
    if name == "false_skips":   # the owner's weekly sample: stable within a week, bounded, the verdicts with it
        sample = lucy_signals.skip_sample(state, NOW, n=2)
        assert sample == lucy_signals.skip_sample(state, NOW+60, n=2) and len(sample) == 2
        assert all(s["verdict"] is not None for s in sample)


SEEDED_NAMES = [s[0] for s in SEEDED]


@pytest.mark.parametrize("name, agreed, said, value, n, ok", [
    ("agreement_rate", [True]*19+[False], [], 0.95, 20, False),           # above 0.9 over 20 threads: flagged
    ("agreement_rate", [True]*18+[False, "owner"], [], 0.9, 20, True),    # at 0.9: not flagged; the owner's go is no agreement
    ("agreement_rate", [False]*5+[True]*20, [], 1.0, 20, False),          # only the newest 20 threads count
    ("confidence_calibration", [], [("lucy", [], "high")]*20, None, 0, None),            # no act: no outcome, not counted
    ("confidence_calibration", [], [("lucy", [True], "0.9"), ("luke", [], "low")]*20, 0.1, 20, True)])
def test_theory_of_mind_measures(stores, cfg, name, agreed, said, value, n, ok):
    """Plan 46 T4e: the agreement rate over the newest signals.agreement_threads threads and the calibration error of
    confidence lines against act outcomes, judged at the default min_samples; a flagged one is said once in the
    librarian's stream (again only when its value changes), and nothing is tuned."""
    state, mind = stores
    cfg["signals.min_samples"] = 20
    threads(state, agreed)
    turns(state, said)
    got = lucy_signals.compute(NOW, state=state, mind_db=mind, names=(name,))
    assert (got[name]["value"], got[name]["n"], got[name]["ok"]) == (pytest.approx(value) if value else value, n, ok)
    lines = lambda: state.execute("SELECT COUNT(*) FROM journal WHERE source='librarian'").fetchone()[0]
    assert len(lucy_signals.explain(state, mind, got, NOW)) == lines() == (ok is False)
    lucy_signals.record(mind, NOW-DAY, values=got)                          # the same value yesterday: not said again
    assert lucy_signals.explain(state, mind, got, NOW) == [] and lines() == (ok is False)
    assert name in lucy_signals.READ_ONLY and name not in lucy_selfmod.SIGNAL.values()


@pytest.mark.parametrize("wrong, right, old, value, ok", [
    (5, 15, 0, 0.25, False),    # over 0.2 of the week's resolved model hypotheses wrong: flagged
    (4, 16, 0, 0.2, True),      # at 0.2: not flagged
    (4, 16, 30, 0.2, True)])    # resolved before the window: not counted
def test_model_mismatch(stores, cfg, wrong, right, old, value, ok):
    """Plan 42 x 44 (ToM 1): the share of the voices' models/ hypotheses resolved within signals.model_days that came
    out contradicted, read-only (said when flagged, never tuned); other sources and older ones are not counted."""
    state, mind = stores
    cfg["signals.min_samples"] = 20
    rows = [("contradicted", NOW-DAY)]*wrong+[("confirmed", NOW-DAY)]*right+[("contradicted", NOW-9*DAY)]*old
    rows += [("contradicted", NOW-DAY)]*10   # a hypothesis from another page: not a model
    for i, (status, at) in enumerate(rows):
        source = "stack:projects/x.md" if i >= wrong+right+old else "stack:models/owner.md"
        mind.execute("INSERT INTO main.edges(src, dst, kind, source, valid_from, valid_to, seen, status) VALUES(?,?,?,?,?,?,?,?)",
                     (f"a{i}", "b", "statement", source, at-1, at if status == "contradicted" else None, at, status))
    got = lucy_signals.compute(NOW, state=state, mind_db=mind, names=("model_mismatch",))["model_mismatch"]
    assert (got["value"], got["n"], got["ok"]) == (pytest.approx(value), 20, ok)
    assert len(lucy_signals.explain(state, mind, {"model_mismatch": got}, NOW)) == (ok is False)
    assert "model_mismatch" in lucy_signals.READ_ONLY and "model_mismatch" not in lucy_selfmod.SIGNAL.values()


@pytest.mark.parametrize("days, baseline", [(0, None), (6, None), (7, 0.5)])
def test_too_little_history(stores, cfg, days, baseline):
    """A fresh store: every signal is "not enough data yet" (never a division by zero) and has no baseline until
    signals.baseline_days daily values exist; the fit says the same."""
    state, mind = stores
    monkey = {name: {"name": name, "value": 0.5, "n": 9} for name in lucy_signals.NAMES}
    for d in range(days, 0, -1):
        lucy_signals.record(mind, NOW-d*DAY, values=monkey)
    got = lucy_signals.compute(NOW, state=state, mind_db=mind)
    assert set(got) == set(lucy_signals.NAMES)
    for name, sig in got.items():
        if name not in ("recall_p95_ms", "tick_p95_ms"):   # in-process timings are seeded by the fixture
            assert (sig["value"], sig["ok"], sig["reason"]) == (None, None, lucy_signals.NOT_ENOUGH)
        assert sig["baseline"] == baseline and sig["days"] == days
    assert lucy_signals.fit(mind, NOW)["reason"] == lucy_signals.NOT_ENOUGH


def actr_rows(d, a=-0.5, per=40):
    """Rows whose used counts follow ACT-R need odds exactly (per rows per cell, round(p·per) of them used)."""
    rows = []
    for age in np.geomspace(0.05, 60, 12):
        for uses in range(0, 6):
            for spacing in (0.5, 3.0, 10.0):
                t = np.maximum(lucy_signals.T_MIN, age+np.arange(max(1, uses))*spacing)
                p = 1/(1+np.exp(-(a+np.log(np.sum(t**-d)))))
                k = int(round(p*per))
                rows += [(float(age), uses, spacing, 1)]*k+[(float(age), uses, spacing, 0)]*(per-k)
    return rows


@pytest.mark.parametrize("d", [0.3, 0.5, 0.7])
def test_fit_recovers_actr_decay(cfg, d):
    cfg["signals.need_curve.fit_rows"] = 100000
    got = lucy_signals.fit(rows=actr_rows(d))
    assert got["best"] == "actr" and abs(got["models"]["actr"]["value"]-d) <= 0.05
    assert set(got["models"]) == set(lucy_signals.MODELS)


@pytest.mark.parametrize("agent, logged", [("lucy", 3), ("luke", 3), ("memory_propose", 0)])
def test_need_curve_log_bounded_and_pruned(stores, cfg, agent, logged):
    """Only a voice's top 3 are logged; a use within the window marks them; the table keeps max_rows and keep_days."""
    state, mind = stores
    cfg.update({"signals.need_curve.max_rows": 20, "signals.need_curve.keep_days": 10})
    need(mind, "doc:ancient", NOW-11*DAY, True)
    hits = [{"id": f"doc:h{i}", "at": NOW-DAY} for i in range(5)]
    lucy_signals.log_recall(agent, hits, now=NOW-100, db=mind)
    assert mind.execute("SELECT COUNT(*) FROM need_curve WHERE ref LIKE 'doc:h%'").fetchone()[0] == logged
    lucy_signals.note_used(agent, ["doc:h0", "doc:h4"], now=NOW-50, db=mind)
    assert mind.execute("SELECT COUNT(*) FROM need_curve WHERE used=1 AND ref LIKE 'doc:h%'").fetchone()[0] == min(1, logged)
    assert mind.execute("SELECT COUNT(*) FROM need_curve WHERE ref='doc:ancient'").fetchone()[0] == 0
    for i in range(30):   # later recalls of a used item carry its uses and age
        lucy_signals.log_recall(agent, hits[:1], now=NOW+i)
    assert len(lucy_signals._queue) <= lucy_signals.QUEUE_MAX
    lucy_signals.flush(mind, NOW+30)
    assert mind.execute("SELECT COUNT(*) FROM need_curve").fetchone()[0] == (20 if logged else 0)
    if logged:
        assert mind.execute("SELECT MAX(uses) FROM need_curve WHERE ref='doc:h0'").fetchone()[0] >= 1
