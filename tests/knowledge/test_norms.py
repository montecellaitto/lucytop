"""norms (plan 35 T6): per-job baselines from the collector's metrics, history and changes; one hard doc per job from
source collector, versioned by its window; the collector's fact statements; fold archives covered old change batches.
Scratch HOME (autouse): every store is a scratch file."""
import json

import pytest

import lucytop.knowledge.library as lucy_library
import lucytop.knowledge.mind as lucy_mind
import lucytop.knowledge.norms as lucy_norms
import lucytop.plane.store as lucy_store

DAY, HOUR = 86400.0, 3600.0
NOW = 1_800_000_000.0 + 12*HOUR   # midday: the window ends at that day's midnight (UTC)


@pytest.fixture
def stores(tmp_path):
    state = lucy_store.open_db(tmp_path/"state.sqlite3")
    kdb = lucy_library.connect(tmp_path/"knowledge.sqlite3")
    mind = lucy_mind.Mind(db=lucy_mind.connect(tmp_path/"world.sqlite3"), state=state, clock=lambda: NOW)
    yield state, kdb, mind
    for db in (state, kdb, mind.db):
        db.close()


def seed(state, now=NOW):
    host, end = lucy_store.local_host(), (now//DAY)*DAY
    with state:
        for h in range(40):   # forty hours of CPU readings: 10, 20, ..., 100, four times over
            minute = int((end-DAY*2+h*HOUR)//60)
            state.execute("INSERT INTO metrics VALUES(?,?,?,?,?,?,?)", (host, "resources", "CPU", minute, 0, 10.0*(h % 10+1), 100))
        state.execute("INSERT INTO metrics VALUES(?,?,?,?,?,?,?)", (host, "resources", "Fans", int((end-HOUR)//60), 1, 1, 1))
        for i in range(14):   # fourteen changes of one service over the week: about 2 a day
            state.execute("INSERT INTO changes VALUES(?,?,?,?,?,?,?)",
                          (host, "system_jobs", end-DAY*7+i*12*HOUR, "changed", "System · com.example.db", "a", "b"))
        state.execute("INSERT INTO changes VALUES(?,?,?,?,?,?,?)",   # outside the window: not counted
                      (host, "system_jobs", end-DAY*30, "changed", "System · com.example.old", "a", "b"))
        state.execute("INSERT INTO changes VALUES(?,?,?,?,?,?,?)",   # another host: not ours
                      ("elsewhere", "docker", end-DAY, "added", "Container · x", "", "y"))
        for i in range(7):
            state.execute("INSERT INTO history VALUES(?,?,?,?,?,?)", (host, "system_jobs", end-DAY*7+i*DAY, "h", "[]", "{}"))


def doc(kdb, id):
    row = kdb.execute("SELECT kind, source, hard, version, meta FROM docs WHERE id=?", (id,)).fetchone()
    text = "\n".join(r[0] for r in kdb.execute("SELECT text FROM chunks WHERE doc=? ORDER BY seq", (id,)))
    return row, text


def test_norms_from_metrics_and_changes(stores):
    state, kdb, mind = stores
    seed(state)
    got = lucy_norms.build(state, kdb, NOW, mind=mind)
    assert got["jobs"] == ["resources", "system_jobs"] and got["docs"] == 2
    (kind, source, hard, version, meta), text = doc(kdb, "norm:resources")
    assert (kind, source, hard) == ("norm", "collector", 1)
    assert "resources · CPU: mean 55, p10 19, p90 91 over 40 hours." in text
    assert "Fans" not in text   # one hour only: under norms.min_samples
    _, text = doc(kdb, "norm:system_jobs")
    assert "System · com.example.db: changes about 2 times per day." in text
    assert "about 1 changed readings per day" in text and "com.example.old" not in text
    assert kdb.execute("SELECT COUNT(*) FROM docs WHERE id='norm:docker'").fetchone()[0] == 0
    facts = mind.db.execute("SELECT src, dst, rel, status, created_by FROM edges WHERE source='norms' ORDER BY src").fetchall()
    assert facts == [("job:resources", "norm:resources", "has", "fact", "collector"),
                     ("job:system_jobs", "norm:system_jobs", "has", "fact", "collector")]
    lucy_norms.build(state, kdb, NOW, mind=mind)   # again: idempotent
    assert mind.db.execute("SELECT COUNT(*) FROM edges WHERE source='norms'").fetchone()[0] == 2


def test_norm_versioned_by_window(stores, settings):
    state, kdb, _ = stores
    seed(state)
    first = lucy_norms.build(state, kdb, NOW)["version"]
    assert first == lucy_norms.build(state, kdb, NOW+HOUR)["version"]   # the same day: the same window
    assert doc(kdb, "norm:resources")[0][3] == first and first.startswith("7d@")
    later = lucy_norms.build(state, kdb, NOW+DAY)["version"]
    assert later != first and doc(kdb, "norm:resources")[0][3] == later
    settings(norms__window_days=3)
    assert lucy_norms.build(state, kdb, NOW+DAY)["version"].startswith("3d@")
    meta = json.loads(doc(kdb, "norm:resources")[0][4])
    start, end, _ = lucy_norms.window(NOW+DAY)
    assert meta["window"] == [start, end] and end-start == 3*DAY


def test_norm_masks_and_bounds(stores, settings):
    state, kdb, _ = stores
    settings(norms__max_labels=1)
    host, end = lucy_store.local_host(), (NOW//DAY)*DAY
    secret = "ghp_"+"a"*36
    with state:
        for label in (f"token {secret}", "B", "C"):
            state.execute("INSERT INTO changes VALUES(?,?,?,?,?,?,?)", (host, "jobx", end-DAY, "added", label, "", ""))
    lucy_norms.build(state, kdb, NOW)
    _, text = doc(kdb, "norm:jobx")
    assert secret not in text and text.count("changes about") == 1


def test_fold_archives_covered_old_changes(stores):
    state, kdb, _ = stores
    start, end, _ = lucy_norms.window(NOW)

    def batch(id, job, at):
        lucy_library.upsert_doc(kdb, {"id": id, "kind": "change", "source": "collector", "ref": id, "title": id, "at": at,
                                      "meta": {"job": job}}, [f"{job} changed at {at}"])
    batch("chg:old", "system_jobs", start-DAY)        # covered and older than the window: folded
    batch("chg:new", "system_jobs", end-HOUR)         # inside the window: kept
    batch("chg:other", "docker", start-DAY)           # no norm covers docker: kept
    assert lucy_norms.fold(kdb, NOW) == []            # no norm yet: nothing folded
    seed(state)
    lucy_norms.build(state, kdb, NOW)
    total = kdb.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
    assert lucy_norms.fold(kdb, NOW) == [lucy_library.chunk_id("chg:old", 0)]
    archived = dict(kdb.execute("SELECT doc, archived FROM chunks WHERE doc LIKE 'chg:%'").fetchall())
    assert archived == {"chg:old": 1, "chg:new": 0, "chg:other": 0}
    assert kdb.execute("SELECT COUNT(*) FROM chunks").fetchone()[0] == total   # archived, never deleted
    assert lucy_norms.fold(kdb, NOW) == []   # nothing left to fold
    assert kdb.execute("SELECT archived FROM chunks WHERE doc='norm:system_jobs'").fetchone()[0] == 0   # norms stay


def test_norm_text_reads_the_narratives():
    """The norms' rule text is the narratives' (prose sources norm, norm.metric, norm.change): your copy changes it."""
    import lucytop.core.config as lucy_config
    import lucytop.knowledge.grammar as lucy_grammar
    import lucytop.lucy.settings as lucy_settings
    norm = {"readings_per_day": 3.0, "metrics": {"CPU": {"mean": 55, "p10": 19, "p90": 91, "hours": 40}},
            "changes": {"Battery": 2.0}}
    assert lucy_norms.render("power", norm, "7d@x") == ["What is normal for power (7d@x): about 3 changed readings per day.",
                                                        "power · CPU: mean 55, p10 19, p90 91 over 40 hours.",
                                                        "power · Battery: changes about 2 times per day."]
    shipped = (lucy_config.ROOT/lucy_grammar.NARRATIVES).read_text(encoding="utf-8")
    mine = shipped.replace('say: "${job} · ${label}: changes about ${per_day} times per day."',
                           'say: "On ${job}, ${label} changes ${per_day} times a day."')
    assert mine != shipped
    lucy_settings.set_file(lucy_grammar.TARGET, mine)
    assert lucy_norms.render("power", norm, "7d@x")[2] == "On power, Battery changes 2 times a day."
