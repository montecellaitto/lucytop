"""State-of-mind snapshots on notable events (plan 35 T5, design 26 §4.2 "a snapshot of a state of mind", design 33
§F.5): a voice's working set and focus become one memory of form snapshot through memory.remember, with about links to
the memories it cites; capped per day. Scratch HOME (autouse): every store is a scratch file."""
import pytest

import lucytop.core.config as lucy_config
import lucytop.knowledge.memory as lucy_memory
import lucytop.knowledge.mind as lucy_mind
import lucytop.knowledge.monologue as lucy_monologue
import lucytop.knowledge.snapshot as lucy_snapshot
import lucytop.plane.store as lucy_store

NOW = 1_800_000_000.0
DAY = 86400.0
SECRET = "ghp_" + "a"*36


@pytest.fixture
def stores(tmp_path):
    state = lucy_store.open_db(tmp_path/"state.sqlite3")
    mind = lucy_mind.Mind(db=lucy_mind.connect(tmp_path/"mind.sqlite3"), state=state, clock=lambda: NOW)
    yield state, mind
    for db in (state, mind.db):
        db.close()


@pytest.fixture
def cfg(monkeypatch):
    values, real = {}, lucy_config.get
    monkeypatch.setattr(lucy_config, "get", lambda k, *a: values[k] if k in values else real(k, *a))
    return values


def think(state, mind, voice="lucy", now=NOW):
    """A memory in the voice's working set beside an entity, and a focus on a task."""
    mid = lucy_memory.remember("nginx fails after a config reload", db=state, now=now-60)
    with mind.db:
        mind.node(f"memory:{mid}", "memory", "nginx fails after a config reload", mid, now)
        mind.node("service:nginx", "entity", "nginx", now=now)
        mind.inject(voice, [f"memory:{mid}", "service:nginx"], 1.0, now=now)
    lucy_monologue.note(voice, "looking at the nginx reload", "fix nginx", db=state, now=now-30)
    lucy_monologue.note(voice, f"the token {SECRET} is in the env file", "fix nginx", db=state, now=now-20)
    return mid


def snapshots(state):
    return [lucy_memory.get(state, r[0]) for r in state.execute("SELECT id FROM memories WHERE form='snapshot' ORDER BY created")]


def test_snapshot_on_focus_close(stores):
    state, mind = stores
    mid = think(state, mind)
    lucy_monologue.note("lucy", "done", "fix nginx", db=state, now=NOW-10)
    got = lucy_snapshot.snapshot("lucy", "focus_closed", mind_db=mind.db, state=state, task="fix nginx", now=NOW)
    assert got is not None
    (row,) = snapshots(state)
    assert row["id"] == got and row["form"] == "snapshot" and row["status"] == "active"
    assert "lucy" in row["sources"]
    text = row["text"]
    assert "focus closed" in text and "fix nginx" in text and "looking at the nginx reload" in text
    assert "nginx fails after a config reload" in text   # the working set
    assert SECRET not in text   # masked before it is stored
    links = lucy_memory.links(state, got)
    assert [(l["dst"], l["kind"]) for l in links] == [(mid, "about")]


def test_snapshot_on_each_notable_reason(stores):
    state, mind = stores
    think(state, mind)
    for reason in lucy_snapshot.NOTABLE:
        assert lucy_snapshot.snapshot("lucy", reason, mind_db=mind.db, state=state, now=NOW)
    assert len(snapshots(state)) == len(lucy_snapshot.NOTABLE)
    assert set(lucy_snapshot.NOTABLE) == {"focus_closed", "decision_approved", "episode_error", "pin"}


def test_snapshot_refuses_unknown_reason_and_voice(stores):
    state, mind = stores
    think(state, mind)
    with pytest.raises(ValueError):
        lucy_snapshot.snapshot("lucy", "whenever", mind_db=mind.db, state=state, now=NOW)
    with pytest.raises(ValueError):
        lucy_snapshot.snapshot("bob", "pin", mind_db=mind.db, state=state, now=NOW)
    assert snapshots(state) == []


def test_snapshot_of_an_empty_mind_writes_nothing(stores):
    state, mind = stores
    assert lucy_snapshot.snapshot("luke", "pin", mind_db=mind.db, state=state, now=NOW) is None
    assert snapshots(state) == []


def test_snapshot_capped_per_day(stores, cfg):
    state, mind = stores
    cfg["mind.snapshots_per_day"] = 2
    think(state, mind)
    assert lucy_snapshot.snapshot("lucy", "pin", mind_db=mind.db, state=state, now=NOW)
    assert lucy_snapshot.snapshot("lucy", "episode_error", mind_db=mind.db, state=state, now=NOW+1)
    assert lucy_snapshot.snapshot("lucy", "pin", mind_db=mind.db, state=state, now=NOW+2) is None   # over the cap
    assert len(snapshots(state)) == 2
    later = NOW+DAY
    with mind.db:
        mind.inject("lucy", ["service:nginx"], 1.0, now=later)
    assert lucy_snapshot.snapshot("lucy", "pin", mind_db=mind.db, state=state, now=later)   # a new day
    assert len(snapshots(state)) == 3


def test_snapshot_text_capped(stores, cfg):
    state, mind = stores
    cfg["mind.snapshot_chars"] = 80
    think(state, mind)
    got = lucy_snapshot.snapshot("lucy", "pin", mind_db=mind.db, state=state, now=NOW)
    assert len(lucy_memory.get(state, got)["text"]) <= 80


def test_snapshot_tunables_in_schema_and_readme():
    schema = lucy_config.schema()
    readme = (lucy_config.ROOT/"config/README.md").read_text(encoding="utf-8")
    for key in ("snapshots_per_day", "snapshot_chars"):
        entry = schema[f"lucytop.yaml:mind.{key}"]
        assert lucy_config.validate_value(entry, lucy_config.get(f"mind.{key}")) == lucy_config.get(f"mind.{key}")
        assert f"mind.{key}" in readme
