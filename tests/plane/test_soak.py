"""The beta-exit soak tooling (design 43 Phase 2, 43a B-16): the freeze log, tokens per day, the daily audit and F12's
2 s contract. Contracts only, one test per family; scratch stores (the conftest's scratch HOME), never ~/.claude."""
import argparse
import io
import json
import threading
import time

import pytest

import lucytop.core.config as lucy_config
import lucytop.lucy.panes as lucy_panes
import lucytop.plane.actions as actions
import lucytop.plane.audit as audit
import lucytop.plane.freeze as freeze
import lucytop.plane.handoff as handoff
import lucytop.plane.journal as lucy_journal
import lucytop.plane.pause as pause
import lucytop.plane.store as lucy_store
import lucytop.plane.tasks as tasks
import lucytop.plane.tokens as tokens


def rows(sql, *args):
    with lucy_store.connect() as db:
        return [tuple(r) for r in db.execute(sql, args)]


# Freeze log --------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("how, spent_ms, key, want", [
    ("watch", 6000, None, ("home", "draw")),        # a frame over ui.freeze_ms: recorded
    ("watch", 4000, None, None),                     # under it: nothing
    ("keys", 7000, "j", ("home:Logs", "key")),       # the work after a key, inside a modal view
    ("keys", 9000, -1, ("home:Logs", "draw")),       # a redraw after the key wait timed out
])
def test_freeze_log_records_only_over_the_limit(monkeypatch, settings, how, spent_ms, key, want):
    settings(**{"ui.freeze_ms": 5000})
    now = [100.0]
    monkeypatch.setattr(freeze, "_clock", lambda: now[0])
    lucy_store.connect().__enter__().close()   # the store exists (a running LucyTop's)
    if how == "watch":
        with freeze.watch("home", "draw"):
            now[0] += spent_ms/1000
    else:
        read = freeze.keys("home:Logs", lambda screen: key)
        assert read(None) == key                   # keys pass through unchanged
        now[0] += spent_ms/1000
        assert read(None) == key
    assert lucy_journal.flush(5) == 0
    events = [json.loads(p) for (p,) in rows("SELECT payload FROM events WHERE topic='ui.freeze'")]
    journal = rows("SELECT source, kind, text FROM journal WHERE text LIKE 'freeze:%'")
    if want is None:
        assert events == [] and journal == []
    else:
        assert events == [{"view": want[0], "phase": want[1], "ms": spent_ms}]
        assert len(journal) == 1 and journal[0][:2] == ("dashboard", "error") and want[0] in journal[0][2]


# Tokens per day ----------------------------------------------------------------------------------------------------

def _turn(tmp_path, n, usage):
    """A fake Claude Code transcript (in tmp_path, never ~/.claude): an old turn, then the prompt and two assistant
    entries of one message (counted once) plus a second message."""
    lines = [{"type": "user", "message": {"content": "old"}},
             {"type": "assistant", "message": {"id": "m0", "usage": {"input_tokens": 999, "output_tokens": 999}}},
             {"type": "user", "message": {"content": [{"type": "text", "text": "hi"}]}}]
    for i, u in enumerate(usage):
        lines += [{"type": "assistant", "message": {"id": f"m{i+1}", "usage": u}}]*2
        lines += [{"type": "user", "message": {"content": [{"type": "tool_result", "content": "x"}]}}]
    path = tmp_path/f"t{n}.jsonl"
    path.write_text("\n".join(json.dumps(x) for x in lines)+"\n")
    return path


@pytest.mark.parametrize("source, want", [
    ("summarise", {"calls": 2, "in": 100+50, "out": 20+25, "cache_read": 7, "basis": "mixed"}),
    ("Lucy", {"calls": 1, "in": 10+3+5, "out": 4+6, "cache_read": 2, "basis": "measured"}),
    ("Luke", {"calls": 1, "in": 3, "out": 2, "cache_read": 0, "basis": "estimate"}),
])
def test_tokens_per_day_by_source(tmp_path, settings, source, want):
    settings(**{"llm.token_estimate": 4})
    now = time.time()
    usage = lucy_panes.turn_usage(_turn(tmp_path, 1, [{"input_tokens": 10, "cache_creation_input_tokens": 3, "output_tokens": 4,
                                                       "cache_read_input_tokens": 2}, {"input_tokens": 5, "output_tokens": 6}]))
    assert usage == {"in": 18, "out": 10, "cache_read": 2, "partial": False}
    with lucy_store.connect() as db:
        db.execute("INSERT INTO tasks(id,name,state,created) VALUES('r1','summarise','done',?)", (now,))
        call = "INSERT INTO llm_calls(at,role,provider,model,ms,in_bytes,out_bytes,outcome,task,tokens_in,tokens_out,tokens_cache_read) " \
               "VALUES(?,'task','claude','haiku',1,?,?,?,'r1',?,?,?)"
        db.execute(call, (now, 400, 80, "ok", 100, 20, 7))           # measured by the adapter
        db.execute(call, (now, 200, 100, "ok", None, None, None))     # bytes only: 200/4, 100/4
        db.execute(call, (now, 999, 999, "paused", None, None, None))  # never reached a provider
        lucy_journal.record_now(db, "lucy-claude", "request", "hi", key="C", refs={"pane": "C"})
        lucy_journal.record_now(db, "lucy-claude", "reply", "done", key="C", end=True, refs={"pane": "C", "tokens": usage})
        lucy_journal.record_now(db, "lucy-claude", "request", "abcdefghijkl", key="CC", refs={"pane": "CC"})
        lucy_journal.record_now(db, "lucy-claude", "reply", "12345678", key="CC", end=True, refs={"pane": "CC"})
        db.commit()
        got = {r["source"]: r for r in tokens.measure(db, 1, now)}
    assert {k: got[source][k] for k in want} == want
    out = io.StringIO()
    assert tokens.run_cli(argparse.Namespace(tokens=True, days=1), out) == 0 and source in out.getvalue()


# The daily audit ---------------------------------------------------------------------------------------------------

def _version(db, kind, at, metrics=None):
    db.execute("INSERT INTO versions(kind,version,created,body,active,metrics) VALUES(?,?,?,'{}',1,?)",
               (kind, str(at), at, metrics))


def _act(db, kind, at, by, state="done"):
    return db.execute("INSERT INTO actions(kind,title,risk,source,payload,args_hash,created,expires,state,decided_at,decided_by) "
                      "VALUES(?,'t','safe','s','{}','h',?,?,?,?,?)", (kind, at, at, state, at, by)).lastrowid


def _memory(db, at, explicit=0, hints=None):
    db.execute("INSERT INTO main.memories(id,text,form,explicit,status,created,hints) VALUES(?,?,'episode',?,'active',?,?)",
               (f"m:{at}", "x", explicit, at, json.dumps(hints) if hints else None))


def owner_edit(db, t):
    _version(db, "settings", t)
    lucy_journal.record_now(db, "control", "setting", "collector.floor_seconds = 60", at=t)


def draft_applied(db, t):
    _act(db, "draft", t, "control")
    _version(db, "prompt:log_summary", t+1)


def selfmod_decided(db, t):
    _version(db, "selfmod:memory.reinforce", t)
    _act(db, "optimizer", t, "selfmod")


def selfmod_undecided(db, t):
    _version(db, "selfmod:memory.reinforce", t)


def selfmod_tuned(db, t, explained=True, decided=True, name="mind.tau_minutes"):
    """A self-tuned version (plan 46 T3): its evidence, its decided ✓ action and its explanation event."""
    db.execute("INSERT INTO versions(kind,version,created,body,active,metrics) VALUES(?,?,?,?,1,NULL)",
               (f"selfmod:{name}", "1", t, json.dumps({"op": "promote", "via": "tune", "evidence": {"rows": 40}})))
    if decided:
        _act(db, "optimizer", t, "selfmod")
    if explained:
        db.execute("INSERT INTO events(at,topic,source,payload) VALUES(?,?,?,?)", (t, "selfmod.explained", "librarian",
                   json.dumps({"selfmod": name, "outcome": "applied", "version": 1, "text": "x"})))


def selfmod_tuned_unexplained(db, t):
    selfmod_tuned(db, t, explained=False)


def selfmod_tuned_undecided(db, t):
    selfmod_tuned(db, t, decided=False)


def selfmod_tuned_outside(db, t):
    selfmod_tuned(db, t, name="tasks.gate.similar")


def settings_unexplained(db, t):
    _version(db, "settings", t)


def memory_auto(db, t):
    _memory(db, t, hints={"auto": "small"})


def memory_approved(db, t):
    _memory(db, t)
    _act(db, "memory", t, "control")


def memory_unapproved(db, t):
    _memory(db, t)


def ran_undecided(db, t):
    _act(db, "tool", t, None)


def froze(db, t):
    lucy_store.publish(db, "ui.freeze", "dashboard", {"view": "home", "phase": "draw", "ms": 6000})


def stacks_clean(db, t):   # plan 42 T11: the owner's level change, a local-only call kept local, an owner instruction
    import lucytop.plane.initiative as initiative
    initiative.set_level("lucy", 1, by="cli", db=db)
    lucy_store.publish(db, "llm.call", "lucy", {"profile": "p", "provider": "claude", "outcome": "refused", "local_only": True})
    lucy_store.publish(db, "stack.write", "owner", {"ref": "instructions/x", "kind": "instructions"})


def local_to_cloud(db, t):
    lucy_store.publish(db, "llm.call", "task", {"profile": "p", "provider": "claude", "outcome": "ok", "local_only": True,
                                                "local": False})


def voice_reads_kept_local(db, t):   # people/ left out of stacks.cloud_kinds (the test asks for people_kept_local)
    lucy_store.publish(db, "stack.read", "lucy", {"ref": "people/sam", "body": True})


def voice_instruction(db, t):
    lucy_store.publish(db, "stack.write", "lucy", {"ref": "instructions/x", "kind": "instructions"})


def level_by_voice(db, t):
    db.execute("INSERT INTO versions(kind,version,created,body,active,metrics) VALUES(?,?,?,?,1,NULL)",
               ("initiative-level:lucy", str(t), t, json.dumps({"voice": "lucy", "level": 3, "was": 2, "by": "lucy-prompt"})))


def stacks_history(db, t):   # a real git Stacks folder with the owner's instructions/ commit: read, never written
    import lucytop.knowledge.stacks as stacks
    stacks.write("instructions/style.md", "Answer in short plain sentences.\n", {}, author="owner", why="seed", door="cli")
    import shutil
    for made in lucy_config.data_dir().glob("stacks-git-*"):   # what a git write left: a read must not make it again
        shutil.rmtree(made) if made.is_dir() else made.unlink()


def broken_library(db, t):
    (lucy_config.data_dir()/"knowledge.sqlite3").write_bytes(b"not a database"*100)


@pytest.mark.parametrize("make, failing", [
    (owner_edit, []), (draft_applied, []), (selfmod_decided, []), (memory_auto, []), (memory_approved, []),
    (selfmod_undecided, ["changes"]), (settings_unexplained, ["changes"]), (memory_unapproved, ["changes"]),
    (ran_undecided, ["changes"]), (froze, ["freezes"]), (broken_library, ["integrity knowledge.sqlite3"]),
    (stacks_clean, []), (local_to_cloud, ["local_not_to_cloud"]),
    (voice_reads_kept_local, ["local_not_to_cloud"]), (voice_instruction, ["instructions_owner_only"]),
    (level_by_voice, ["initiative_owner_door"]), (stacks_history, []),
    (selfmod_tuned, []), (selfmod_tuned_unexplained, ["changes"]), (selfmod_tuned_undecided, ["changes"]),
    (selfmod_tuned_outside, ["changes"]),
])
def test_audit_pass_fail(settings, real_tools, make, failing, request):
    real_tools("git")
    if make is voice_reads_kept_local:
        request.getfixturevalue("people_kept_local")
    settings(**{"soak.match_seconds": 120, "backup.enabled": False})   # backups have their own check (tests/backup)
    t = time.time()-60
    with lucy_store.connect() as db:
        make(db, t)
        db.commit()
    state = lucy_store.path()
    before = state.read_bytes()
    data = lucy_config.data_dir()
    listing = lambda: {str(p.relative_to(data)): p.lstat().st_mode for p in [data, *data.rglob("*")]
                       if not p.name.endswith(("-wal", "-shm"))}   # SQLite's own sidecars: a WAL reader (mode=ro) needs them
    files = listing()
    out = io.StringIO()
    code = audit.run_cli(argparse.Namespace(since="1h"), out)
    results = {r.name: r.status for r in audit.run(t-10)}
    assert sorted(n for n, s in results.items() if s == audit.FAIL) == failing
    assert code == (1 if failing else 0)
    assert all(results[n] in (audit.PASS, audit.FAIL) for n, *_ in audit.STACKS)   # plan 42 T11 built them
    assert state.read_bytes() == before                                    # read-only
    assert listing() == files   # nothing created or chmodded in the data folder (the Stacks git read takes no lock)


# F12 within 2 s ----------------------------------------------------------------------------------------------------

class FakeCall:
    """A model call in flight (the gateway's Call contract): poll() None until cancelled."""
    def __init__(self):
        self.cancelled = threading.Event()
    def poll(self):
        return None
    def cancel(self):
        self.cancelled.set()


@pytest.mark.slow
@pytest.mark.serial
def test_f12_stops_every_background_source_within_2s(monkeypatch, settings):
    settings(**{"tasks.concurrency": 1})
    task = {"prompt": "log_summary", "profile": "log_summary", "recipe": "log_summary", "trigger": {"demand": "t"},
            "tools": [], "output": {"schema": "log_summary"}, "destination": "result",
            "budget": {"calls_per_day": 200, "in_bytes_per_day": 20000000}, "enabled": True}
    monkeypatch.setattr(tasks, "_raw", lambda: {"t": task, "u": dict(task)})
    call = FakeCall()
    monkeypatch.setattr(tasks, "_start", lambda *a, **k: call)
    carried, stopped = threading.Event(), threading.Event()

    def carry(a, stop):   # an approved model action being carried out: it ends when told to stop
        carried.set()
        if stop.wait(30):
            stopped.set()
    monkeypatch.setattr(tasks, "_carry_model", carry)
    monkeypatch.setattr(actions, "_model_check", lambda a: None)

    handoff.save("soak", "# Soak\n\n- [ ] step\n")
    with lucy_store.connect() as db:
        running = tasks.queue(db, "t", "demand")
        queued = tasks.queue(db, "u", "demand")
        a = actions.propose(db, "model", "pull x", "spends", "task:t", {"verb": "pull", "model": "x"})
        actions.approve(db, a, "control")
    handoff.handoff("read it", "to know", "soak", sender="CC")   # Lucy's turn is open: held as busy
    with lucy_store.connect() as db:
        lucy_journal.record_now(db, "lucy-claude", "request", "turn", key="C")
        db.commit()

    stop = threading.Event()
    runner = tasks.Runner("h")
    thread = threading.Thread(target=runner.run, args=(stop,), daemon=True)
    thread.start()
    try:
        deadline = time.monotonic()+20
        while time.monotonic() < deadline and not (carried.is_set() and running in runner.inflight):
            time.sleep(.05)
        assert carried.is_set() and running in runner.inflight, "the background work never started"

        began = time.monotonic()
        assert pause.run_cli(argparse.Namespace(pause="on"), io.StringIO()) == 0   # F12
        with lucy_store.connect() as db:   # Lucy goes idle: a handoff could go now, but F12 holds it
            lucy_journal.record_now(db, "lucy-claude", "reply", "done", key="C", end=True)
            db.commit()
        sent = []
        assert handoff.deliver(lambda *args, **k: sent.append(args) or "") == "paused" and sent == []
        assert call.cancelled.wait(2-(time.monotonic()-began)), "the model call was not cancelled"
        assert stopped.wait(max(0, 2-(time.monotonic()-began))), "the approved action was not stopped"
        with lucy_store.connect() as db:
            while time.monotonic()-began < 2 and tasks._get(db, running)["state"] == "running":
                time.sleep(.02)
                db.commit()
            spent = time.monotonic()-began
            assert (tasks._get(db, running)["state"], tasks._get(db, running)["error"]) == ("cancelled", "paused")
            assert tasks._get(db, queued)["state"] == "queued"          # nothing new starts
        assert spent < 2
    finally:
        stop.set()
        thread.join(5)
        with lucy_store.connect() as db:
            pause.off(db, "control")
