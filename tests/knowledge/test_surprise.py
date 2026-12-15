"""Doc 51 §6 step 3 (mechanisms 1 and 13): surprise-gated perception and forecasts as the source of waking. Each
stream is predicted from its own past; a departure in its own sd reaches attention and, past mind.surprise_raise, may
wake a voice (Initiative's machine event); a repeated surprise habituates, a new pattern dishabituates; a consistent
trend is forecast before it crosses; the rhythm makes a weekly cycle expected. Arithmetic only: no model call. F12 and
level 0 for the machine event are rows of tests/plane/test_initiative.py's nudge test. Scratch HOME (autouse)."""
import json
import threading
import time

import pytest

import lucytop.knowledge.mind as lucy_mind
import lucytop.knowledge.surprise as lucy_surprise
import lucytop.plane.initiative as lucy_initiative
import lucytop.plane.store as store

MONDAY = 1_799_798_400.0   # a wall time on an hour boundary
STEADY = [10, 11, 9, 10]
LEVEL = [100, 101, 99, 100]


def feed(values, step=60.0, start=MONDAY):
    p = lucy_surprise.Perception()
    return p, [p.observe("metric:job:x", v, start+i*step) for i, v in enumerate(values)]


def raised(got):
    return [bool(g and g.raised) for g in got]


@pytest.mark.parametrize("case", ["steady", "spike", "habituates", "dishabituates", "forecast", "rhythm", "young rhythm",
                                  "norm forecast", "rare", "full", "full in steps", "full, restarted"])
def test_perception(case):
    if case == "steady":   # a steady stream never wakes, whatever its own noise
        _, got = feed(STEADY*20)
        assert not any(raised(got))
    elif case == "spike":
        _, got = feed(STEADY*4+[100])
        assert raised(got)[-1] and got[-1].z >= lucy_surprise.setting("surprise_raise")
    elif case == "habituates":   # the same spike again and again (every 4 minutes): it fades
        _, got = feed(STEADY*4+[100, 10, 10, 10]*8)
        spikes = [r for g, r in zip(got, raised(got)) if g and g.value == 100]
        assert spikes[0] and not spikes[-1]
    elif case == "dishabituates":   # habituated to rises; a fall is a new pattern, and after it the rise is new again
        _, got = feed(LEVEL*4+[200, 100, 100, 100]*4+[0, 100, 100, 100, 200])
        flags = raised(got)
        assert not flags[16+12] and flags[32] and flags[-1]
    elif case == "forecast":   # a steady climb: forecast with lead time before it departs, then hit
        p, got = feed([100.0+2*i for i in range(60)])
        forecasts = [i for i, g in enumerate(got) if g and g.lead is not None]
        now = [i for i, g in enumerate(got) if g and g.lead is None and g.raised]
        assert forecasts and got[forecasts[0]].attended and not got[forecasts[0]].wakes and got[forecasts[0]].lead > 0
        assert not now or forecasts[0] < now[0]
        made, hits = p.outcomes()
        assert made and hits and hits[0][2] > hits[0][1]   # crossed after it was forecast: a hit with lead time
    elif case == "young rhythm":   # a daily peak: the hour of day expects it by the third day, long before the week does
        _, got = feed([500.0 if h % 24 == 9 else 100.0+(h % 2) for h in range(4*24)], step=3600.0)
        assert raised(got)[9] and not raised(got)[3*24+9]
    elif case == "norm forecast":   # a slow fill the running prediction follows still crosses its norm: forecast
        p = lucy_surprise.Perception()
        p.prior("metric:job:x", 83.0, 1.0)
        p.norm("metric:job:x", 83.0, 1.0)
        got = [p.observe("metric:job:x", 83.0+0.5*i, MONDAY+i*3600.0) for i in range(12)]
        assert any(g and g.lead is not None for g in got) and p.outcomes()[0]
    elif case == "rare":   # a count that is always 0 (a stable label gone): one is a surprise, whatever the scale
        p = lucy_surprise.Perception()
        p.prior("gone:job", 0.0, 0.0, rare=True, rhythmic=False)
        got = [p.observe("gone:job", v, MONDAY+i*60.0, rare=True, rhythmic=False) for i, v in enumerate([0]*20+[1])]
        assert raised(got) == [False]*20+[True]
    elif case.startswith("full"):   # a volume filling: "full in about N days" wakes once; again only after its trend
        # ended. In steps: df's whole-number percent, one point every few hours, still forecast. Restarted (the mind
        # loop's meta, every reading): no new wait for the hourly means, no second wake
        assert [lucy_surprise.storage(*a) for a in (("Disk used", "50.0"), ("Data", "9.1 used · 30.5 free · 40 GiB total"),
                                                    ("CPU", "50"), ("Disk used", "500"))] == [(50.0, 100.0), (30.5, 0.0), None, None]
        p, key = lucy_surprise.Perception(), "space:storage:Disk used"
        if case == "full":
            values = [80+0.2*i for i in range(30)]
            values += [values[-1]-0.5*i for i in range(1, 25)]
            values += [values[-1]+0.2*i for i in range(1, 30)]
        else:
            values = [float(84+i//3) for i in range(24)]   # 84, 84, 84, 85, 85, 85, 86 ... (restarted: the same)
        got = []
        for i, v in enumerate(values):
            if case == "full, restarted":
                p, kept = lucy_surprise.Perception(), json.loads(json.dumps(p.spaces()))
                p.restore(kept)
            got.append(p.level(key, v, MONDAY+i*3600.0, 100.0))
        full = [i for i, g in enumerate(got) if g and g.full]
        assert all(got[i].raised and got[i].bound == 100 for i in full)
        assert len(full) == (2 if case == "full" else 1) and full[0] >= lucy_surprise.FULL_POINTS-1
        if case == "full":
            assert full[0] < 30 < 54 < full[1]
    else:   # hourly readings: hour 30 of each week is high; after two weeks that is expected there, not elsewhere
        week = [500.0 if h == 30 else 100.0+(h % 2) for h in range(168)]
        p, got = feed(week*3, step=3600.0)
        assert raised(got)[30] and not raised(got)[2*168+30]   # the first high hour surprises; the third week's does not
        elsewhere = p.observe("metric:job:x", 500.0, MONDAY+(3*168+10)*3600)
        assert elsewhere is not None and elsewhere.raised


@pytest.mark.parametrize("x, p10, p90, out", [(9.0, 0.2, 1.0, True), (0.6, 0.2, 1.0, False), (1.0, 0.2, 1.0, False),
                                              (1.01, 0.2, 1.0, True), (0.5, 0.5, 0.5, False), (0.6, 0.5, 0.5, True)])
def test_gate_outside_is_the_norm_band_at_the_default(x, p10, p90, out):
    """The novelty gate's "outside the norm" (plan 46 T10a) on the measured scale: at mind.surprise_attend's default it
    is outside p10-p90 as before."""
    assert lucy_surprise.outside(x, p10, p90) is out


@pytest.fixture
def state():
    db = store.open_db()
    yield db
    db.close()


@pytest.mark.parametrize("case", ["steady", "spike"])
def test_loop_wakes_only_on_a_machine_surprise(case, state):
    """Through the mind loop: a collector job changing as it always does raises nothing; a reading far past its norm
    publishes mind.surprise with wake true, which Initiative's nudger takes as its machine event. No llm_calls row."""
    calls = state.execute("SELECT COUNT(*) FROM llm_calls").fetchone()[0]
    loop = lucy_mind.Loop(threading.Event())
    loop.mind = lucy_mind.Mind(state=state, clock=lambda: MONDAY+3600)
    with loop.mind.db:
        loop.mind.node("norm:apps", "concept", "what is normal for apps", per_reading=1.0, every=60.0)
    counts = [0, 1, 2, 1]*5+([40] if case == "spike" else [1])
    loop.cycle([{"id": i, "topic": "state.changed.apps", "source": "collector", "payload": {"count": c}, "at": MONDAY+i*60}
                for i, c in enumerate(counts)], 100.0)
    woke = [json.loads(p) for p, in state.execute("SELECT payload FROM events WHERE topic='mind.surprise'")]
    assert [w["stream"] for w in woke if w.get("wake")] == (["changes:apps"] if case == "spike" else [])
    for w in woke:
        assert lucy_initiative.Nudger("lucy").wanted({"topic": "mind.surprise", "source": "librarian", "payload": w})
    assert not lucy_initiative.Nudger("lucy").wanted({"topic": "mind.surprise", "source": "librarian",
                                                      "payload": {"voice": "lucy", "why": "missed"}})   # never a missed anticipation
    assert state.execute("SELECT COUNT(*) FROM llm_calls").fetchone()[0] == calls   # perception adds no model call


@pytest.mark.parametrize("batches, wakes", [
    ([[("cpu:CPU", 10)], [("cpu:Core 1", 10)], [("cpu:CPU", 9)]], 1),       # one episode of a kind: one wake
    ([[("cpu:CPU", 10)], [("cpu:CPU", 25)]], 2),                             # clearly worse (past HABIT_SPAN): again
    ([[("cpu:CPU", 10)], [("cpu:CPU", .5), ("cpu:Core 1", .2)], [("cpu:CPU", 10)]], 2),   # back to normal, then again
    ([[("cpu:CPU", 10)], [("gpu:GPU", 10)]], 2),                             # another kind
    ([[("cpu:CPU", 10)], [("gpu:GPU", .5)], [("cpu:CPU", 10)]], 1)])         # another job read normal: still open
def test_one_wake_per_kind_per_episode(state, batches, wakes):
    """Day 2's repeat wakes (DP): a kind (job and direction) raised stays quiet while its departure persists, whichever
    row reads it; it wakes again only clearly worse (surprise.HABIT_SPAN) or after it read normal; kinds are apart."""
    now = [MONDAY]
    loop = lucy_mind.Loop(threading.Event())
    loop.mind = lucy_mind.Mind(state=state, clock=lambda: now[0])
    for batch in batches:
        now[0] += 120   # past the raise cooldown
        loop._surprised([lucy_surprise.Surprise("metric:"+k, 50.0+z, 50.0, z, z, True) for k, z in batch])
    got = [json.loads(p) for p, in state.execute("SELECT payload FROM events WHERE topic='mind.surprise'")]
    assert sum(1 for w in got if w.get("wake")) == wakes


@pytest.mark.parametrize("plan, wakes", [
    ([(120, ["A"]), (180, ["A", "B"])], 2),      # one drive goes, another an hour later: two things, two wakes
    ([(120, ["A"]), (130, []), (150, ["A"])], 1)])   # the same drive flapping within the hour: one
def test_one_wake_per_kind_per_episode_gone(state, monkeypatch, plan, wakes):
    """gone:<job> (DP): one episode per thing that went, not per job: another label going raises as usual while the
    first is still out; the same label raises again only once it is back and stable (an hour)."""
    now = [MONDAY]
    monkeypatch.setattr(time, "time", lambda: now[0])
    loop = lucy_mind.Loop(threading.Event())
    loop.mind = lucy_mind.Mind(state=state, clock=lambda: now[0])
    base = [["Disk used", "50"], ["/Volumes/A", "1 used · 2 free · 3 GiB total"], ["/Volumes/B", "1 used · 5 free · 6 GiB total"]]
    seen = [0]

    def at(minute, out):
        now[0] = MONDAY+minute*60
        store.write(state, store.local_host(), "volumes", [r for r in base if r[0].rsplit("/", 1)[-1] not in out], 60,
                    kind="state")
        rows = state.execute("SELECT id, at, topic, source, payload FROM events WHERE id>? ORDER BY id", (seen[0],)).fetchall()
        seen[0] = rows[-1][0] if rows else seen[0]
        loop._perceive([{"id": r[0], "at": r[1], "topic": r[2], "source": r[3], "payload": json.loads(r[4] or "null")}
                        for r in rows])
    at(0, [])
    for minute, out in plan:
        at(minute, out)
    got = [json.loads(p) for p, in state.execute("SELECT payload FROM events WHERE topic='mind.surprise'")]
    assert sum(1 for w in got if w.get("wake") and w["stream"] == "gone:volumes") == wakes
