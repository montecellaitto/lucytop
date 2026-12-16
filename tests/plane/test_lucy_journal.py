import json
import time

import pytest

import lucytop.cli as lucytop
import lucytop.knowledge.monologue as lucy_monologue
import lucytop.plane.journal as lucy_journal
import lucytop.plane.store as lucy_store


def one(sql, *args):
    with lucy_store.connect() as db:
        return db.execute(sql, args).fetchone()


def col(sql, *args):
    with lucy_store.connect() as db:
        return [r[0] for r in db.execute(sql, args)]


def test_unknown_source_or_kind_raises():
    with pytest.raises(ValueError):
        lucy_journal.record("nobody", "action", "x")
    with pytest.raises(ValueError):
        lucy_journal.record("lazy", "shout", "x")
    assert "setting" in lucy_journal.KINDS and "control" in lucy_journal.SOURCES


def test_record_masks_caps_and_groups(settings):
    settings(journal__entry_chars=40)
    lucy_journal.record("lazy", "request", "token=ghp_" + "a"*36 + " " + "x"*80, key="r1", refs={"cmd": "token=ghp_" + "b"*36})
    assert lucy_journal.flush(2) == 0
    row = one("SELECT text, episode, refs FROM journal")
    assert "ghp_" not in row["text"] and len(row["text"]) <= 40 and row["text"].endswith("…")
    assert row["episode"].startswith("lazy|r1|") and "ghp_" not in row["refs"]
    ev = one("SELECT topic, payload FROM events WHERE topic='journal.lazy'")
    assert json.loads(ev["payload"]) == {"id": 1, "kind": "request", "episode": row["episode"]}


def test_key_episode_ends_and_publishes():
    lucy_journal.record("lazy", "request", "a", key="r1")
    lucy_journal.record("lazy", "reply", "b", key="r1", end=True)
    lucy_journal.record("lazy", "request", "c", key="r1")
    lucy_journal.flush(2)
    assert len(set(col("SELECT episode FROM journal"))) == 2
    assert col("SELECT topic FROM events WHERE topic='episode.ended'") == ["episode.ended"]
    payload = json.loads(one("SELECT payload FROM events WHERE topic='episode.ended'")["payload"])
    assert payload["source"] == "lazy" and payload["entries"] == 2 and payload["id"].startswith("lazy|r1|")


def test_gap_groups_unkeyed_and_sweep_ends(settings):
    settings(journal__episode_gap_seconds=60)
    for at in (0, 30, 200):
        lucy_journal.record("dashboard", "action", f"x{at}", at=1000+at)
    lucy_journal.flush(2)
    assert len(set(col("SELECT episode FROM journal"))) == 2
    with lucy_store.connect() as db:
        assert lucy_journal.sweep(db, 1000+400) == 2
        assert lucy_journal.sweep(db, 1000+400) == 0
    assert one("SELECT COUNT(*) AS n FROM episodes WHERE ended IS NULL")["n"] == 0
    assert len(col("SELECT id FROM events WHERE topic='episode.ended'")) == 2


def test_switches_off_drop(settings):
    settings(**{"journal.sources.lazy": False})
    lucy_journal.record("lazy", "request", "dropped")
    lucy_journal.record("dashboard", "action", "kept")
    settings(journal__enabled=False)
    lucy_journal.record("dashboard", "action", "off")
    lucy_journal.flush(2)
    with lucy_store.connect() as db:
        assert lucy_journal.record_now(db, "dashboard", "action", "off too") is None
        with db:
            assert lucy_journal.record_now(db, "control", "setting", "edit history") is not None
    assert col("SELECT text FROM journal ORDER BY id") == ["kept", "edit history"]


def test_dedupe_within_window():
    lucy_journal.record("dashboard", "action", "selected docker")
    lucy_journal.record("dashboard", "action", "selected docker")
    lucy_journal.record("dashboard", "command", "selected docker")
    lucy_journal.flush(2)
    assert col("SELECT kind FROM journal ORDER BY id") == ["action", "command"]
    with lucy_store.connect() as db:  # record_now always writes (the edit history)
        with db:
            lucy_journal.record_now(db, "control", "setting", "settings undone")
            lucy_journal.record_now(db, "control", "setting", "settings undone")
    assert len(col("SELECT id FROM journal WHERE source='control'")) == 2


@pytest.mark.slow
@pytest.mark.serial
def test_record_never_blocks_on_locked_store(settings):
    settings(journal__queue_max=3, collector__busy_timeout_ms=100)
    lucy_store.open_db().close()
    hold = lucy_store.open_db()
    hold.execute("BEGIN EXCLUSIVE")
    t = time.perf_counter()
    [lucy_journal.record("dashboard", "action", f"a{i}") for i in range(5)]
    assert time.perf_counter() - t < 0.05
    hold.rollback()
    hold.close()
    assert lucy_journal.flush(5) == 0
    texts = col("SELECT text FROM journal")
    assert "journal: 2 entries dropped" in texts and len(texts) == 4


def test_later_runs_on_the_queue():
    lucy_journal.later(lambda db: db.execute("INSERT INTO llm_calls(at,role,outcome) VALUES(1,'task','ok')"))
    lucy_journal.flush(2)
    assert col("SELECT outcome FROM llm_calls") == ["ok"]


def test_prune_journal_and_usage(settings):
    settings(journal__days=1, llm__usage_days=1)
    now = time.time()
    with lucy_store.connect() as db:
        with db:
            for age in (2*86400, 60):
                db.execute("INSERT INTO journal(at,host,source,kind,episode,text) VALUES(?,'h','lazy','request','e','t')", (now-age,))
                db.execute("INSERT INTO llm_calls(at,role,outcome) VALUES(?,'task','ok')", (now-age,))
            db.execute("INSERT INTO episodes VALUES('old',?,?,'h','lazy',NULL)", (now-3*86400, now-2*86400))
            db.execute("INSERT INTO episodes VALUES('open',?,NULL,'h','lazy',NULL)", (now-3*86400,))
            db.execute("INSERT INTO episodes VALUES('new',?,?,'h','lazy',NULL)", (now-90, now-60))
        got = lucy_store.prune(db, now)
    assert (got["journal"], got["episodes"], got["llm_calls"]) == (1, 1, 1)
    assert sorted(col("SELECT id FROM episodes")) == ["new", "open"]
    assert len(col("SELECT id FROM journal")) == 1 and len(col("SELECT id FROM llm_calls")) == 1


def test_prune_skips_usage_without_its_key(settings, monkeypatch):
    import lucytop.core.config as lucy_config
    real = lucy_config.get

    def get(k, *a):
        if k == "llm.usage_days":
            raise KeyError(k)
        return real(k, *a)
    monkeypatch.setattr(lucy_config, "get", get)
    with lucy_store.connect() as db:
        with db:
            db.execute("INSERT INTO llm_calls(at,role,outcome) VALUES(1,'task','ok')")
        assert lucy_store.prune(db, time.time())["llm_calls"] == 0


def test_evict_journal_tier(settings):
    now = time.time()
    with lucy_store.connect() as db:
        with db:
            db.executemany("INSERT INTO journal(at,host,source,kind,episode,text) VALUES(?,'h','lazy','output','e',?)",
                           [(now-i, "x"*2000) for i in range(200)])
        settings(store__max_mb=0.01, store__target_pct=50, store__evict_batch=20, store__evict_order=["journal"])
        got = lucy_store.prune(db, now)
    assert list(got["evicted"]) == ["journal"] and got["journal"] == 200


def test_evict_episodes_never_open(settings):
    now = time.time()
    with lucy_store.connect() as db:
        with db:
            db.executemany("INSERT INTO episodes VALUES(?,?,?,'h','lazy',?)",
                           [(f"e{i}", now-i, None if i % 2 else now-i, "s"*2000) for i in range(200)])
        settings(store__max_mb=0.01, store__target_pct=50, store__evict_batch=20, store__evict_order=["episodes"])
        got = lucy_store.prune(db, now)
    assert list(got["evicted"]) == ["episodes"] and got["episodes"] == 100
    assert one("SELECT COUNT(*) AS n FROM episodes WHERE ended IS NULL")["n"] == 100


def test_timeline_filters_and_format():
    lucy_journal.record("lazy", "request", "is docker running", key="r1", at=time.time()-5)
    lucy_journal.record("lazy", "reply", "yes\nit is", key="r1", end=True, at=time.time()-4)
    lucy_journal.record("dashboard", "action", "selected docker", at=time.time()-3)
    lucy_journal.flush(2)
    items = lucy_journal.timeline(time.time()-60)
    assert [i["kind"] for i in items] == ["request", "reply", "action"]
    assert [i["kind"] for i in lucy_journal.timeline(time.time()-60, source="dashboard")] == ["action"]
    assert len(lucy_journal.timeline(time.time()-60, episode=items[0]["episode"])) == 2
    assert [i["kind"] for i in lucy_journal.timeline(time.time()-60, limit=1)] == ["action"]
    lines = lucy_journal.format_timeline(items, time.time())
    assert lines[0] == f"── episode {items[0]['episode']} ──"
    assert lines[1].endswith("  lazy         request   is docker running") and lines[2].endswith("reply     yes it is")
    assert lines[3] == "" and lines[4].startswith("── episode dashboard||")


def test_cli_journal_prints_timeline(capsys):
    assert lucytop.main(["--journal", "--since", "1h"]) == 1   # no store yet
    lucy_journal.record("lazy", "request", "is docker running", key="r9")
    lucy_journal.flush(2)
    assert lucytop.main(["--journal", "--since", "1h", "--source", "lazy"]) == 0
    out = capsys.readouterr().out
    assert "── episode lazy|r9|" in out and "is docker running" in out


def test_bad_writes_dropped_and_writer_keeps_going(capsys):
    lucy_journal.record("dashboard", "action", "before")
    lucy_journal.later(lambda db: db.execute("INSERT INTO nope VALUES(1)"))          # missing table
    lucy_journal.later(lambda db: db.execute("INSERT INTO llm_calls VALUES(,"))      # malformed SQL
    lucy_journal.record("dashboard", "action", "after")
    assert lucy_journal.flush(5) == 0
    lucy_journal.record("lazy", "request", "later still")
    assert lucy_journal.flush(5) == 0
    texts = col("SELECT text FROM journal ORDER BY id")   # the writer may split the four items over two batches
    assert [t for t in texts if not t.startswith("journal:")] == ["before", "after", "later still"]
    assert sum(int(t.split()[1]) for t in texts if t.startswith("journal:")) == 2
    assert capsys.readouterr() == ("", "")


def test_unwritable_store_is_silent_and_reason_kept(capfd, tmp_path):
    lucy_store.open_db().close()
    folder = lucy_store.path().parent
    folder.chmod(0o755)
    try:
        lucy_journal.record("dashboard", "action", "lost")
        lucy_journal.flush(2)
        assert lucy_journal._dropped[lucy_store.path()][0] == 1 and "private" in lucy_journal.last_error
    finally:
        folder.chmod(0o700)
    lucy_journal.record("dashboard", "action", "next")
    assert lucy_journal.flush(2) == 0
    texts = col("SELECT text FROM journal ORDER BY id")
    assert "next" in texts and any(t.startswith("journal: 1 entries dropped (") and "private" in t for t in texts)
    assert capfd.readouterr() == ("", "")


def test_unexpected_batch_error_keeps_writer_alive(monkeypatch, capfd):
    real = lucy_journal._batch
    monkeypatch.setattr(lucy_journal, "_batch", lambda db, items: (_ for _ in ()).throw(RuntimeError("boom")))
    lucy_journal.record("dashboard", "action", "lost")
    assert lucy_journal.flush(2) == 0
    assert lucy_journal._writer.is_alive() and lucy_journal.last_error == "boom"
    monkeypatch.setattr(lucy_journal, "_batch", real)
    lucy_journal.record("dashboard", "action", "kept")
    assert lucy_journal.flush(2) == 0
    assert "kept" in col("SELECT text FROM journal")
    assert capfd.readouterr() == ("", "")


def test_evict_llm_calls_tier(settings):
    now = time.time()
    with lucy_store.connect() as db:
        with db:
            db.executemany("INSERT INTO llm_calls(at,role,provider,model,outcome,task) VALUES(?,'task','claude',?,'ok',NULL)",
                           [(now-i, "m"*2000) for i in range(200)])
        settings(store__max_mb=0.01, store__target_pct=50, store__evict_batch=20, store__evict_order=["llm_calls"])
        got = lucy_store.prune(db, now)
    assert list(got["evicted"]) == ["llm_calls"] and got["llm_calls"] == 200


REPO = __import__("pathlib").Path(lucy_store.__file__).resolve().parents[3]


def hook(key, payload):
    import subprocess
    import sys
    data = payload if isinstance(payload, (bytes, str)) else json.dumps(payload)
    return subprocess.run([sys.executable, str(REPO/"lucytop.py"), "--journal-hook", key], input=data if isinstance(data, bytes)
                          else data.encode(), capture_output=True, cwd=REPO, timeout=30)


def prompt_context(stdout):
    """The additionalContext a UserPromptSubmit hook printed (plan 29 Task 11: only that JSON object on stdout)."""
    got = json.loads(stdout)
    assert list(got) == ["hookSpecificOutput"] and got["hookSpecificOutput"]["hookEventName"] == "UserPromptSubmit"
    return got["hookSpecificOutput"]["additionalContext"]


def transcript(path, *texts):
    lines = [{"type": "user", "message": {"role": "user", "content": "hi"}}]
    for text in texts:
        lines.append({"type": "assistant", "message": {"role": "assistant", "content": [
            {"type": "tool_use", "name": "x", "input": {}}, {"type": "text", "text": text}]}})
    path.write_text("\n".join(json.dumps(line) for line in lines)+"\n")
    return str(path)


@pytest.mark.slow
def test_hook_prompt_then_stop_one_episode(tmp_path):
    lucy_store.open_db().close()
    talk = transcript(tmp_path/"t.jsonl", "first answer", "the final answer")
    got = hook("CC", {"hook_event_name": "UserPromptSubmit", "session_id": "s1", "transcript_path": talk, "prompt": "is docker up"})
    assert got.returncode == 0 and lucy_monologue.DOWN in prompt_context(got.stdout)
    got = hook("CC", {"hook_event_name": "Stop", "session_id": "s1", "transcript_path": talk, "stop_hook_active": False})
    assert (got.returncode, got.stdout) == (0, b"")
    with lucy_store.connect() as db:
        rows = [dict(r) for r in db.execute("SELECT source, kind, text, episode, refs FROM journal ORDER BY id")]
        owner = [r for r in rows if r["source"] == "user"]   # plan 44 T4b: a prompt typed into a voice pane is an owner door
        rows = [r for r in rows if r["source"] != "user"]
        ended = db.execute("SELECT ended FROM episodes WHERE id=?", (rows[0]["episode"],)).fetchone()[0]
    assert [(r["source"], r["kind"], r["text"]) for r in rows] == [("lucy-claude", "request", "is docker up"),
                                                                   ("lucy-claude", "finding", "the final answer"),
                                                                   ("lucy-claude", "reply", "the final answer")]
    assert rows[0]["episode"] == rows[1]["episode"] == rows[2]["episode"] and rows[0]["episode"].startswith("lucy-claude|CC|") and ended
    assert json.loads(rows[0]["refs"]) == {"pane": "CC", "session": "s1"}
    assert json.loads(rows[1]["refs"])["monologue"] == "stream"   # the reply's head joins that voice's own stream
    assert [(r["kind"], r["text"]) for r in owner] == [("finding", "→ Luke: is docker up")]
    hook("CC", {"hook_event_name": "Stop", "session_id": "s1", "transcript_path": talk, "stop_hook_active": True})
    assert len(col("SELECT id FROM journal")) == 4


@pytest.mark.slow
def test_hook_masks_prompt():
    lucy_store.open_db().close()
    secret = "ghp_" + "a"*36
    got = hook("C", {"hook_event_name": "UserPromptSubmit", "session_id": "s2", "prompt": f"use token={secret} please"})
    assert got.returncode == 0 and secret.encode() not in got.stdout and prompt_context(got.stdout)
    texts = col("SELECT text FROM journal")
    assert len(texts) == 1 and secret not in texts[0]
    got = hook("C", {"hook_event_name": "UserPromptSubmit", "session_id": "s2", "prompt": "deploy with AKIA" + "Q"*16})
    assert secret not in "".join(col("SELECT text FROM journal")) and "QQQQ" not in "".join(col("SELECT text FROM journal"))
    assert all(secret not in (p or "") for p in col("SELECT payload FROM events"))
    assert all(secret not in (r or "") for r in col("SELECT refs FROM journal"))


@pytest.mark.slow
def test_hook_bad_input_silent_exit0(tmp_path):
    lucy_store.open_db().close()
    for payload in (b"\xff\x00 not json", "[1,2]", {"hook_event_name": "UserPromptSubmit", "prompt": 7},
                    {"hook_event_name": "Elsewhere", "prompt": "x"}):
        got = hook("C", payload)
        assert (got.returncode, got.stdout) == (0, b""), payload
    assert col("SELECT kind FROM journal") == []
    got = hook("C", {"hook_event_name": "Stop", "session_id": "s", "transcript_path": str(tmp_path/"gone.jsonl")})
    assert (got.returncode, got.stdout, got.stderr) == (0, b"", b"")
    assert col("SELECT text FROM journal") == ["(no reply text)"]
    got = hook("bogus key", {"hook_event_name": "UserPromptSubmit", "prompt": "x"})
    assert (got.returncode, got.stdout) == (0, b"")


def test_hook_transcript_not_owned_ignored(tmp_path, monkeypatch):
    import os
    import lucytop.lucy.panes as lucy_panes
    talk = transcript(tmp_path/"t.jsonl", "secret answer")
    assert lucy_panes.last_reply(talk) == "secret answer"
    (tmp_path/"link.jsonl").symlink_to(talk)
    assert lucy_panes.last_reply(str(tmp_path/"link.jsonl")) is None
    assert lucy_panes.last_reply(str(tmp_path)) is None
    real = os.getuid()
    monkeypatch.setattr(os, "getuid", lambda: real+1)
    assert lucy_panes.last_reply(talk) is None


def test_hook_reads_only_the_transcript_tail(tmp_path, settings):
    import lucytop.lucy.panes as lucy_panes
    settings(journal__transcript_tail_kb=16)
    talk = tmp_path/"t.jsonl"
    transcript(talk, "early answer")
    with open(talk, "a") as f:
        f.write(json.dumps({"type": "user", "message": {"role": "user", "content": "x"*40000}})+"\n")
    assert lucy_panes.last_reply(str(talk)) is None
    with open(talk, "a") as f:
        f.write(json.dumps({"type": "assistant", "message": {"content": "plain text reply"}})+"\n")
    assert lucy_panes.last_reply(str(talk)) == "plain text reply"


@pytest.mark.slow
@pytest.mark.serial
def test_hook_in_process_is_bounded(monkeypatch, settings):
    import io
    import lucytop.lucy.panes as lucy_panes
    settings(journal__hook_timeout=2)
    lucy_store.open_db().close()
    hold = lucy_store.open_db()
    hold.execute("BEGIN EXCLUSIVE")
    out = io.StringIO()
    t = time.monotonic()
    payload = json.dumps({"hook_event_name": "UserPromptSubmit", "session_id": "s", "prompt": "held"})
    assert lucy_panes.journal_hook("C", io.BytesIO(payload.encode()), out) == 0
    assert time.monotonic()-t < 1.6 and lucy_monologue.DOWN in prompt_context(out.getvalue())   # doc 51: the hook builds a keyword packet that says so
    hold.rollback()
    hold.close()
    assert col("SELECT text FROM journal") == []


@pytest.mark.slow
def test_hook_sensitive_prompt_and_reply_omitted(tmp_path):
    lucy_store.open_db().close()
    for i, text in enumerate(("my token is abc123def456", "the secret is swordfish", "cat ~/.ssh/id_rsa")):
        talk = transcript(tmp_path/f"t{i}.jsonl", f"you said: {text}")
        assert hook("C", {"hook_event_name": "UserPromptSubmit", "session_id": "s", "prompt": text}).returncode == 0
        assert hook("C", {"hook_event_name": "Stop", "session_id": "s", "transcript_path": talk}).returncode == 0
    assert col("SELECT text FROM journal ORDER BY id") == ["[sensitive content omitted]"]*6


def launch_hook(args, payload=b"", env=None, stdin=None):
    import os
    import subprocess
    import sys
    t = time.monotonic()
    proc = subprocess.Popen([sys.executable, str(REPO/"lucytop.py"), *args], stdin=stdin or subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=REPO, env={**os.environ, **(env or {})})
    try:
        out, _ = proc.communicate(payload if stdin is None else None, timeout=30)   # stderr drained too; bounded
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.communicate()
        raise
    return proc.returncode, out, time.monotonic()-t


@pytest.mark.slow
def test_hook_failures_before_it_runs_exit0(tmp_path):
    assert launch_hook(["--journal-hook"])[:2] == (0, b"")                       # argparse would exit 2
    assert launch_hook(["--journal-hook", "C", "--no-such-flag"])[:2] == (0, b"")
    site = tmp_path/"site"
    site.mkdir()
    (site/"sitecustomize.py").write_text(
        "import sys\nclass Broken:\n    def find_spec(self, name, path=None, target=None):\n"
        "        if name == 'lucytop.cli':\n            raise ImportError('broken on purpose')\n"
        "sys.meta_path.insert(0, Broken())\n")
    payload = json.dumps({"hook_event_name": "UserPromptSubmit", "prompt": "x"}).encode()
    assert launch_hook(["--journal-hook", "C"], payload, {"PYTHONPATH": str(site)})[:2] == (0, b"")


@pytest.mark.slow
@pytest.mark.serial
def test_hook_bound_starts_at_process_start():
    import subprocess
    lucy_store.open_db().close()
    payload = json.dumps({"hook_event_name": "UserPromptSubmit", "session_id": "s", "prompt": "late"}).encode()
    code, out, took = launch_hook(["--journal-hook", "C"], payload, {"LUCYTOP_HOOK_STARTED": repr(time.time()-10)})
    assert (code, out) == (0, b"") and took < 3
    assert col("SELECT text FROM journal") == []
    held = subprocess.Popen(["sleep", "30"], stdout=subprocess.PIPE)   # a stdin that never closes
    try:
        code, out, took = launch_hook(["--journal-hook", "C"], stdin=held.stdout)
    finally:
        held.kill()
        held.wait()
    assert (code, out) == (0, b"") and took < lucy_config_get("journal.hook_timeout")


def lucy_config_get(key):
    import lucytop.core.config as lucy_config
    return lucy_config.get(key)


def test_action_helper_kinds():
    lucy_journal.action("Connections", "Turn Wi-Fi off — en0 → ✓ done", {"group": "Wi-Fi", "name": "en0"})
    lucy_journal.action("Inspector", "SIGTERM worker (42) → refused", ok=False)
    lucy_journal.action("Inspector", "export TOKEN=abc")   # SENSITIVE: the omit marker, never the text
    assert lucy_journal.flush(2) == 0
    with lucy_store.connect() as db:
        rows = db.execute("SELECT source, kind, text, refs FROM journal ORDER BY id").fetchall()
    assert [(r["source"], r["kind"]) for r in rows] == [("dashboard", "action"), ("dashboard", "error"), ("dashboard", "action")]
    assert rows[0]["text"] == "Connections: Turn Wi-Fi off — en0 → ✓ done"
    assert json.loads(rows[0]["refs"]) == {"target": {"group": "Wi-Fi", "name": "en0"}} and rows[1]["refs"] is None
    assert "TOKEN" not in rows[2]["text"] and "omitted" in rows[2]["text"]


def test_selection_deduped(monkeypatch):
    import lucytop.lazy.terminal as lazy_terminal
    monkeypatch.setenv("TMUX", "/tmp/fake,1,0")
    monkeypatch.setattr(lazy_terminal.sp, "run", lambda *a, **k: None)
    monkeypatch.setattr(lazy_terminal, "identity", lambda data: "Mon Dec 13 10:00:00 2026 worker")
    for _ in range(5):
        lazy_terminal.publish("pid", Name="worker", PID="42")
    lazy_terminal.publish("Cleared")
    assert lucy_journal.flush(2) == 0
    assert col("SELECT text FROM journal") == ["pid: selected worker"]


def test_view_open_journaled(monkeypatch):
    import lucytop.ui.overview as ui
    monkeypatch.delenv("TMUX_PANE", raising=False)
    ui.mark_busy(True, "Inspector")
    ui.mark_busy(False)
    ui.mark_busy(True)   # no view named: nothing recorded
    assert lucy_journal.flush(2) == 0
    assert col("SELECT text FROM journal WHERE source='dashboard'") == ["Inspector: opened"]


@pytest.mark.slow
@pytest.mark.serial
def test_viewer_never_blocks_on_journal():
    import lucytop.ui.explorer as ex
    from unittest.mock import patch
    lucy_store.open_db().close()
    locker = lucy_store.open_db()
    locker.execute("BEGIN EXCLUSIVE")
    try:
        with patch.object(ex, "still_same", return_value=True), patch.object(ex.os, "kill", lambda *a: None):
            started = time.monotonic()
            ex.signal_process("42", "worker", "SIGTERM")
            lucy_journal.action("Connections", "Turn Wi-Fi off → ✓ done")
            assert time.monotonic()-started < .05
    finally:
        locker.rollback()
        locker.close()
    assert lucy_journal.flush(5) == 0
    assert len(col("SELECT id FROM journal WHERE source='dashboard'")) == 2


def test_summary_activity_allow_list(monkeypatch):
    import lucytop.plane.summary as lucy_summary
    monkeypatch.setattr(lucy_store, "local_host", lambda: "h")
    with lucy_store.connect() as db:
        with db:
            for source, kind, text in (("dashboard", "action", "pid: selected worker"), ("lazy", "output", "ls output"),
                                       ("lazy", "command", "ls"), ("lazy", "request", "is docker running\nmore lines"),
                                       ("lazy", "reply", "yes"), ("control", "setting", "ui.x = 1"),
                                       ("user", "approval", "draft applied"), ("collector", "finding", "changes: network 2"),
                                       ("dashboard", "error", "Inspector: SIGTERM worker (42) → refused")):
                lucy_journal.record_now(db, source, kind, text)
        spec = {"name": "activity", "from": "journal", "since": "24h", "max_rows": 20}
        lines, total = lucy_summary._source_lines(db, "h", spec, time.time())
    text = "\n".join(lines)
    assert total == 6 and len(lines) == 6
    assert "selected" not in text and "ls output" not in text and "lazy command" not in text
    assert "lazy request: is docker running (" in text and "more lines" not in text
    for kept in ("setting", "approval", "finding", "dashboard error", "lazy reply"):
        assert kept in text
