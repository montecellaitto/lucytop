import json
import sqlite3
import time

import pytest

import lucytop.plane.actions as actions
import lucytop.plane.store as lucy_store

SECRET = "ghp_" + "a"*36


@pytest.fixture
def db():
    with lucy_store.connect() as db:
        yield db


@pytest.fixture
def clock(monkeypatch):
    now = [time.time()]
    monkeypatch.setattr(actions, "_now", lambda: now[0])

    class Clock:
        def __call__(self):
            return now[0]

        def advance(self, s):
            now[0] += s
    return Clock()


def topics(db):
    return [r[0] for r in db.execute("SELECT topic FROM events WHERE topic LIKE 'action.%' ORDER BY id")]


def test_propose_masks_and_hashes(db):
    i = actions.propose(db, "tool", "read x", "spends", "task:log_summary", {"tool": "read_file", "args": {"path": "/x"}, "k": SECRET})
    a = actions.get(db, i)
    assert a.state == "proposed" and "ghp_" not in json.dumps(a.payload) and len(a.args_hash) == 64
    assert a.args_hash == actions.digest({"tool": "read_file", "args": {"path": "/x"}, "k": SECRET})
    assert "ghp_" not in json.dumps([tuple(r) for r in db.execute("SELECT * FROM events")])
    j = db.execute("SELECT kind, text, refs FROM journal").fetchone()
    assert j["kind"] == "approval" and "read x" in j["text"] and json.loads(j["refs"]) == {"action": i}


def test_propose_refuses_unknown_kind_or_risk(db):
    with pytest.raises(ValueError):
        actions.propose(db, "shell", "x", "safe", "lucy", {})
    with pytest.raises(ValueError):
        actions.propose(db, "tool", "x", "risky", "lucy", {})
    assert db.execute("SELECT COUNT(*) FROM actions").fetchone()[0] == 0


def test_approve_stale_target_refused(db):
    i = actions.propose(db, "draft", "prompt x", "safe", "lucy", {"draft": "d1"}, target_base="h1")
    with pytest.raises(ValueError, match="Changed since this draft"):
        actions.approve(db, i, "control", check=lambda a: "Changed since this draft — ask Lucy again")
    a = actions.get(db, i)
    assert a.state == "stale" and a.note == "Changed since this draft — ask Lucy again"
    with pytest.raises(ValueError):
        actions.approve(db, i, "control")


def test_approve_only_from_an_owner_door(db):
    i = actions.propose(db, "tool", "x", "safe", "lucy", {})
    with pytest.raises(ValueError):
        actions.approve(db, i, "task")
    assert actions.get(db, i).state == "proposed"


def test_expired_cannot_be_approved(db, clock):
    i = actions.propose(db, "tool", "x", "safe", "lucy", {}, ttl=1)
    clock.advance(2)
    with pytest.raises(ValueError, match="expired"):
        actions.approve(db, i, "control")
    assert actions.get(db, i).state == "expired"


def test_expire_sweeps_only_past_proposed(db, clock):
    old = actions.propose(db, "tool", "a", "safe", "lucy", {}, ttl=1)
    new = actions.propose(db, "tool", "b", "safe", "lucy", {}, ttl=100)
    assert actions.expire(db, clock()+2) == 1
    assert (actions.get(db, old).state, actions.get(db, new).state) == ("expired", "proposed")
    assert actions.expire(db, clock()+2) == 0


def test_lifecycle_and_events(db):
    i = actions.propose(db, "tool", "x", "spends", "task:t", {"a": 1})
    a = actions.approve(db, i, "control")
    assert a.state == "approved" and a.decided_by == "control" and a.decided_at
    assert actions.start(db, i) is True and actions.get(db, i).state == "running"
    assert actions.start(db, i) is False
    actions.finish(db, i, True, result_ref="run:1", note="ok")
    a = actions.get(db, i)
    assert (a.state, a.result_ref, a.note) == ("done", "run:1", "ok")
    assert topics(db) == ["action.proposed", "action.approved", "action.started", "action.finished"]
    with pytest.raises(ValueError):
        actions.finish(db, i, False)


def test_reject(db):
    i = actions.propose(db, "command", "rm x", "deletes", "lazy", {"cmd": "rm x"})
    a = actions.reject(db, i, "lazy")
    assert a.state == "rejected" and a.decided_by == "lazy" and topics(db)[-1] == "action.rejected"
    with pytest.raises(ValueError):
        actions.approve(db, i, "control")


def test_start_waits_while_paused(db, monkeypatch):
    i = actions.propose(db, "tool", "x", "safe", "lucy", {})
    actions.approve(db, i, "control")
    monkeypatch.setattr(actions, "_blocked", lambda db: True)
    assert actions.start(db, i) is False and actions.get(db, i).state == "approved"


def test_record_decided_is_closed(db):
    i = actions.record_decided(db, "command", "Bash ls " + SECRET, "spends", "lucy", {"cmd": "ls"}, "lucy-prompt", ok=False)
    a = actions.get(db, i)
    assert a.state == "failed" and a.decided_by == "lucy-prompt" and "ghp_" not in a.title
    assert actions.listing(db) == [] and [x.id for x in actions.listing(db, states=None)] == [i]
    assert actions.get(db, actions.record_decided(db, "tool", "t", "safe", "lucy", {}, "lucy-prompt", ok=True)).state == "done"


def test_listing_newest_first_and_kinds(db):
    a = actions.propose(db, "tool", "a", "safe", "lucy", {})
    b = actions.propose(db, "draft", "b", "safe", "lucy", {})
    assert [x.id for x in actions.listing(db)] == [b, a]
    assert [x.id for x in actions.listing(db, kinds=("draft",))] == [b]
    assert actions.get(db, 999) is None


def test_reconcile_running_to_unknown(db):
    i = actions.propose(db, "tool", "x", "safe", "lucy", {})
    actions.approve(db, i, "control")
    actions.start(db, i)
    assert actions.reconcile(db) == 1
    a = actions.get(db, i)
    assert (a.state, a.note) == ("unknown", "interrupted")
    assert actions.reconcile(db) == 0


def test_counts_soon_and_deletes(db, clock, settings):
    settings(actions__soon_seconds=600)
    actions.propose(db, "tool", "a", "safe", "lucy", {}, ttl=60)
    actions.propose(db, "command", "b", "deletes", "lazy", {}, ttl=3600)
    gone = actions.propose(db, "tool", "c", "safe", "lucy", {}, ttl=3600)
    actions.reject(db, gone, "control")
    assert actions.counts(db, clock()) == {"open": 2, "soon": 1, "deletes": 1}


def test_eviction_never_removes_open_actions(db, settings):
    now = time.time()
    for n in range(50):
        actions.record_decided(db, "tool", f"t{n}", "safe", "lucy", {"blob": "x"*4000}, "lucy-prompt", ok=True)
    keep = [actions.propose(db, "tool", f"open{n}", "safe", "lucy", {"blob": "y"*4000}) for n in range(3)]
    if lucy_store.table_sizes(db, ["actions"]) is None:
        pytest.skip("this SQLite has no dbstat")
    settings(store__table_max_mb={"actions": 0.001}, store__evict_order=["actions"], store__evict_batch=10, store__target_pct=50)
    got = lucy_store.prune(db, now)
    assert got["actions"] == 50 and list(got["evicted"]) == ["actions"]
    assert sorted(r[0] for r in db.execute("SELECT id FROM actions")) == sorted(keep)


def test_retention_drops_old_closed_rows_only(db, settings):
    settings(actions__retention_days=1)
    old = time.time()-2*86400
    with db:
        db.execute("INSERT INTO actions(kind,title,risk,source,payload,created,expires,state) VALUES('tool','a','safe','lucy','{}',?,?,'done')", (old, old))
        db.execute("INSERT INTO actions(kind,title,risk,source,payload,created,expires,state) VALUES('tool','b','safe','lucy','{}',?,?,'proposed')", (old, old))
    assert lucy_store.prune(db, time.time())["actions"] == 1
    assert [r[0] for r in db.execute("SELECT state FROM actions")] == ["proposed"]


def test_existing_store_gains_the_actions_table():
    file = lucy_store.path()
    file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    old = sqlite3.connect(file)
    old.executescript("CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT); INSERT INTO meta VALUES('schema_version','1');")
    old.close()
    with lucy_store.connect() as db:
        assert db.execute("SELECT name FROM sqlite_master WHERE name='actions'").fetchone()


def test_approve_refused_when_check_outlasts_expiry(db, clock):
    i = actions.propose(db, "tool", "x", "safe", "lucy", {}, ttl=1)
    with pytest.raises(ValueError, match="expired"):
        actions.approve(db, i, "control", check=lambda a: clock.advance(2))
    a = actions.get(db, i)
    assert (a.state, a.decided_at) == ("expired", None) and "action.approved" not in topics(db)


@pytest.fixture
def racing(monkeypatch):
    """The sweep's row list is read, then another connection moves the first row before the sweep writes."""
    real = actions._ids

    def arm(move):
        def ids(db, sql, args=()):
            got = real(db, sql, args)
            with lucy_store.connect() as other:
                move(other, got[0])
            return got
        monkeypatch.setattr(actions, "_ids", ids)
    return arm


def test_expire_skips_rows_decided_during_the_sweep(db, clock, racing):
    a, b = (actions.propose(db, "tool", t, "safe", "lucy", {}, ttl=1) for t in "ab")
    racing(lambda other, i: actions.reject(other, i, "control"))
    assert actions.expire(db, clock()+2) == 1
    assert (actions.get(db, a).state, actions.get(db, b).state) == ("rejected", "expired")


def test_reconcile_skips_rows_finished_during_the_sweep(db, racing):
    ids = [actions.propose(db, "tool", t, "safe", "lucy", {}) for t in "ab"]
    for i in ids:
        actions.approve(db, i, "control")
        actions.start(db, i)
    racing(lambda other, i: actions.finish(other, i, True))
    assert actions.reconcile(db) == 1
    assert [actions.get(db, i).state for i in ids] == ["done", "unknown"]


def test_reject_from_approved_but_never_running(db):
    i = actions.propose(db, "tool", "x", "safe", "lucy", {})
    actions.approve(db, i, "control")
    assert actions.reject(db, i, "control").state == "rejected"
    j = actions.propose(db, "tool", "y", "safe", "lucy", {})
    actions.approve(db, j, "control")
    actions.start(db, j)
    with pytest.raises(ValueError, match="running"):
        actions.reject(db, j, "control")
    assert actions.get(db, j).state == "running"


def test_target_base_and_reason_are_masked(db):
    i = actions.propose(db, "draft", "x", "safe", "lucy", {}, target_base="k=" + SECRET)
    with pytest.raises(ValueError) as err:
        actions.approve(db, i, "control", check=lambda a: "token " + SECRET + " moved")
    a = actions.get(db, i)
    assert "ghp_" not in str(err.value) and "ghp_" not in a.note and "ghp_" not in a.target_base


def test_approval_is_not_the_last_gate(db):
    """A draft target that changes after approval: start(check) turns the row stale, and the draft's apply refuses."""
    import lucytop.core.config as lucy_config
    import lucytop.lucy.settings as lucy_settings
    import lucytop.lucy.drafts as lucy_drafts
    base = lucy_config.prompt_layers("lazy_agent")["base"]
    d = lucy_drafts.create("prompt", "lazy_agent", "DRAFT " + base, "draft")
    i = actions.propose(db, "draft", "prompt lazy_agent", "safe", "lucy", {"draft": d.id}, target_base=d.base_hash)

    def check(a):
        return lucy_drafts.CHANGED if lucy_drafts.changed(lucy_drafts.load(a.payload["draft"])) else None
    actions.approve(db, i, "control", check=check)
    lucy_settings.set_prompt("lazy_agent", "OWNER " + base)
    assert actions.start(db, i, check=check) is False
    a = actions.get(db, i)
    assert (a.state, a.note) == ("stale", lucy_drafts.CHANGED) and "action.started" not in topics(db)
    with pytest.raises(ValueError, match="Changed since this draft"):
        lucy_drafts.apply(d.id)


@pytest.mark.parametrize("source,by,speaker", [("librarian", None, "Librarian"), ("task:memory_coalesce", None, "Tasks"),
                                               ("mind:hypotest", None, "Librarian"), ("lucy", None, "Lucy"),
                                               ("luke", None, "Luke"), ("librarian", "control", "You")])
def test_bus_attributes_an_action_to_who_acted(db, source, by, speaker):
    """B54: the Bus chat said "You · Decision #1 proposed" for the librarian's proposal; You is only an owner door."""
    import lucytop.knowledge.mind.thoughts as lucy_thoughts
    i = actions.propose(db, "memory", "remember x", "safe", source, {"text": "x"})
    if by:
        actions.reject(db, i, by)
    e = db.execute("SELECT source FROM events WHERE topic LIKE 'action.%' ORDER BY id DESC LIMIT 1").fetchone()
    assert lucy_thoughts.speaker(e[0])[0] == speaker
