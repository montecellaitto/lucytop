import json
import os
import time

import pytest
import yaml

import lucytop.core.config as lucy_config
import lucytop.llm.gateway as lucy_llm
import lucytop.lucy.settings as lucy_settings
import lucytop.plane.journal as lucy_journal
import lucytop.plane.store as lucy_store

SECRET = "ghp_" + "a"*36


def col(sql, *args):
    with lucy_store.connect() as db:
        return [r[0] for r in db.execute(sql, args)]


def dump_tables(*tables):
    with lucy_store.connect() as db:
        return "\n".join(json.dumps([list(r) for r in db.execute(f"SELECT * FROM {t}")]) for t in tables)


def write_overrides(tree):
    path = lucy_config.overrides_path()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(tree))
    lucy_config.reset()


def gone(pid, wait=3):
    deadline = time.monotonic()+wait
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(.05)
    return False


def test_claude_argv_matches_legacy():
    assert lucy_llm.ClaudeCLI().argv("P", "haiku")[1:] == ["-p", "--tools", "", "--strict-mcp-config", "--disable-slash-commands",
        "--no-session-persistence", "--setting-sources", "", "--system-prompt", "P", "--output-format", "json", "--model", "haiku"]
    legacy = ["CLI", "-p", "--tools", "", "--strict-mcp-config", "--disable-slash-commands", "--no-session-persistence",
              "--setting-sources", "", "--system-prompt", "P", "--output-format", "json"]   # lazy_terminal.claude_args before Task 4 removed it, plus the JSON answer (plan 35 K8)
    assert lucy_llm.ClaudeCLI().argv("P", None, cli="CLI") == legacy
    assert lucy_llm.ClaudeCLI().argv("P", "haiku", cli="CLI") == legacy[:-2]+["--output-format", "json", "--model", "haiku"]


def test_claude_argv_with_task_server():
    server = ["/py", "/repo/src/lucytop/lucy/mcp.py", "--profile", "task", "--grant", "summary,events", "--run", "r1"]
    plain = lucy_llm.ClaudeCLI().argv("P", None, cli="CLI")
    got = lucy_llm.ClaudeCLI().argv("P", None, cli="CLI", server=server, grant=("summary", "events"))
    i = got.index("--mcp-config")
    assert got[:i] == plain[:5] and got[i+4:] == plain[5:]   # the sandbox flags stay; built-in tools stay off
    assert json.loads(got[i+1]) == {"mcpServers": {"lucytop": {"type": "stdio", "command": "/py", "args": server[1:]}}}
    assert got[i+2:i+4] == ["--allowedTools", "mcp__lucytop__summary,mcp__lucytop__events,mcp__lucytop__request_tool"]


def test_task_server_only_for_task_calls_and_mcp_providers(fake_cli, monkeypatch):
    monkeypatch.setattr(lucy_llm, "_paused", lambda source:False)   # MCP wiring; pause and its timeout have separate checks
    server = ["/bin/echo", "x"]
    for source, grant, srv in (("lazy", (), server), ("task", ("Bad name",), server), ("task", (), []),
                               ("task", (), ["/bin/echo", 3])):
        with pytest.raises(ValueError):
            lucy_llm.start("log_summary", "p", "{}", source=source, grant=grant, server=srv)
    assert lucy_llm.call("log_summary", "p", "{}", source="task", grant=("summary",), server=server).ok
    argv = fake_cli.argv.read_text().splitlines()
    assert "--mcp-config" in argv and argv[argv.index("--allowedTools")+1] == "mcp__lucytop__summary,mcp__lucytop__request_tool"
    monkeypatch.setattr(lucy_llm.ADAPTERS["claude"], "serves_mcp", False)   # a provider without MCP: a need block instead
    assert lucy_llm.call("log_summary", "p", "{}", source="task", grant=("summary",), server=server).ok
    assert "--mcp-config" not in fake_cli.argv.read_text().splitlines()


def test_caps_vocabulary_and_claude_caps():
    assert lucy_llm.CAPS == frozenset({"sessions", "tools", "mcp", "json", "stream", "local", "notools", "catalog"})
    claude = lucy_llm.ADAPTERS["claude"]
    assert claude.name == "claude" and claude.caps == frozenset({"sessions", "tools", "mcp", "json", "stream", "notools",
                                                                    "catalog"})   # catalog: it takes the task tool server
    assert all(a.caps <= lucy_llm.CAPS for a in lucy_llm.ADAPTERS.values())


def test_gateway_masks_before_send(fake_cli):
    r = lucy_llm.call("lazy_classify", "sys", "key " + SECRET, source="lazy")
    assert r.ok and r.text.strip() == "OK" and r.provider == "claude" and r.model == "haiku"
    lucy_journal.flush(2)
    assert "ghp_" not in fake_cli.stdin_seen() and "key " in fake_cli.stdin_seen()
    assert "ghp_" not in dump_tables("journal", "llm_calls", "events")


def test_prompt_masked_and_bytes_payload_decoded(fake_cli):
    r = lucy_llm.call("lazy_classify", "sys " + SECRET, ("{\"line\": \"é " + SECRET + "\"}").encode(), source="lazy")
    assert r.ok
    assert "ghp_" not in fake_cli.argv.read_text() and "ghp_" not in fake_cli.stdin_seen() and "é" in fake_cli.stdin_seen()


def test_oversize_refused_not_cut(settings, fake_cli):
    settings(**{"llm.profiles.lazy_classify.max_in_bytes": 256})
    r = lucy_llm.call("lazy_classify", "sys", "x"*1000, source="lazy")
    assert r.outcome == "refused" and "over the lazy_classify cap" in r.error and "1003 bytes" in r.error
    assert not fake_cli.stdin_seen()
    lucy_journal.flush(2)
    assert col("SELECT outcome FROM llm_calls") == ["refused"]


def test_unavailable_provider_falls_back_then_reports(settings, no_cli):
    settings(**{"llm.profiles.lazy_answer.fallbacks": ["claude:haiku"]})
    assert lucy_llm.route("lazy_answer") == [("claude", None), ("claude", "haiku")]
    r = lucy_llm.call("lazy_answer", "p", "{}", source="lazy")
    assert r.outcome == "unavailable" and "claude CLI not found" in r.error and not r.ok
    lucy_journal.flush(2)
    assert col("SELECT outcome FROM llm_calls") == ["unavailable"]


def test_fallback_used_when_primary_unknown(settings, fake_cli):
    settings(**{"llm.profiles.lazy_answer.provider": "nobody", "llm.profiles.lazy_answer.fallbacks": ["claude:sonnet"]})
    assert lucy_llm.check("lazy_answer") == ["unknown provider nobody"]
    r = lucy_llm.call("lazy_answer", "p", "{}", source="lazy")
    assert r.ok and (r.provider, r.model) == ("claude", "sonnet")
    assert "--model\nsonnet" in fake_cli.argv.read_text()


def test_capability_refusal_names_it(settings, fake_cli):
    assert lucy_llm.check("lazy_answer") == []
    settings(**{"llm.profiles.lazy_answer.needs": ["local"]})
    assert lucy_llm.check("lazy_answer") == ["claude lacks local (needed by lazy_answer)"]
    r = lucy_llm.call("lazy_answer", "p", "{}", source="lazy")
    assert r.outcome == "unavailable" and "claude lacks local" in r.error


def test_check_reports_missing_cli(no_cli):
    assert lucy_llm.check("lazy_answer") == ["claude: claude CLI not found"]


def test_bad_model_refused_never_sent(fake_cli):
    r = lucy_llm.call("lazy_answer", "p", "{}", model="--dangerously-skip-permissions", source="lazy")
    assert r.outcome == "refused" and "model" in r.error and not fake_cli.argv.exists()
    with pytest.raises(ValueError):
        lucy_llm.route("lazy_answer", model="-x")


@pytest.mark.slow
@pytest.mark.serial
def test_start_poll_never_blocks(slow_cli):
    call = lucy_llm.start("lazy_answer", "p", "{}", source="lazy")
    began = time.monotonic()
    assert call.poll() is None
    assert time.monotonic()-began < .01
    call.cancel()
    result = call.wait(5)
    assert result is not None and call.poll() is result


@pytest.mark.slow
def test_timeout_kills_group(slow_cli):
    call = lucy_llm.start("lazy_answer", "p", "{}", source="lazy", timeout=1)
    result = call.wait(6)
    assert result is not None and result.outcome == "timeout" and "1" in result.error
    parent, child = map(int, slow_cli.pids.read_text().split())
    assert gone(parent) and gone(child)


@pytest.mark.slow
def test_profile_timeout_used(slow_cli, settings):
    settings(**{"llm.profiles.lazy_answer.timeout": 1})
    result = lucy_llm.call("lazy_answer", "p", "{}", source="lazy")
    assert result.outcome == "timeout"


@pytest.mark.slow
@pytest.mark.serial
def test_cancel(slow_cli):
    call = lucy_llm.start("lazy_answer", "p", "{}", source="lazy")
    deadline = time.monotonic()+5
    while not slow_cli.pids.exists() and time.monotonic() < deadline:
        time.sleep(.02)
    began = time.monotonic()
    call.cancel()
    assert time.monotonic()-began < .1        # never waits for the SIGKILL step
    result = call.wait(5)
    assert result.outcome == "cancelled"
    parent, child = map(int, slow_cli.pids.read_text().split())
    assert gone(parent) and gone(child)
    lucy_journal.flush(2)
    assert col("SELECT outcome FROM llm_calls") == ["cancelled"]


def test_call_interrupted_cancels_the_process(slow_cli, monkeypatch):
    """Ctrl-C while call() waits (Lazy's classify, the optimizer) stops the provider, as subprocess.run did."""
    real, seen = lucy_llm.Call.wait, []

    def wait(self, timeout):
        if not seen:
            seen.append(self)
            deadline = time.monotonic()+5
            while not slow_cli.pids.exists() and time.monotonic() < deadline:
                time.sleep(.02)
            raise KeyboardInterrupt
        return real(self, timeout)
    monkeypatch.setattr(lucy_llm.Call, "wait", wait)
    with pytest.raises(KeyboardInterrupt):
        lucy_llm.call("lazy_classify", "p", "{}", source="lazy")
    parent, child = map(int, slow_cli.pids.read_text().split())
    assert gone(parent) and gone(child)
    assert real(seen[0], 5).outcome == "cancelled"


def test_output_capped(fake_cli, settings):
    settings(**{"llm.profiles.lazy_classify.max_out_bytes": 10})
    fake_cli.out.write_text("0123456789abcdef")
    r = lucy_llm.call("lazy_classify", "sys", "x", source="lazy")
    assert r.ok and r.text == "0123456789" and r.usage == {"in_bytes": 4, "out_bytes": 10, "truncated": True}


@pytest.mark.slow
@pytest.mark.serial
def test_endless_output_bounded_and_stopped(fake_cli, settings):
    pids = fake_cli.bin.parent/"loop.pid"
    fake_cli.claude(f'echo $$ > "{pids}"\nwhile :; do printf xxxxxxxxxxxxxxxx; done')
    settings(**{"llm.profiles.lazy_answer.max_out_bytes": 1024})
    began = time.monotonic()
    r = lucy_llm.call("lazy_answer", "p", "{}", source="lazy", timeout=20)
    assert time.monotonic()-began < 3
    assert r.outcome == "ok" and r.usage["truncated"] is True and len(r.text.encode()) == 1024
    assert gone(int(pids.read_text()))


@pytest.mark.slow
@pytest.mark.serial
def test_child_that_never_reads_stdin_still_bounded(fake_cli, settings):
    fake_cli.claude("echo early\nsleep 30")
    began = time.monotonic()
    r = lucy_llm.call("lazy_answer", "p", "x"*200000, source="lazy", timeout=1)
    assert r.outcome == "timeout" and time.monotonic()-began < 5


def test_accounting_failure_never_strands_the_call(fake_cli, monkeypatch, capfd):
    monkeypatch.setattr(lucy_llm, "_account", lambda call, result: 1/0)
    r = lucy_llm.start("lazy_classify", "sys", "x", source="lazy").wait(5)
    assert r is not None and r.ok
    assert capfd.readouterr().err == ""


def test_provider_masked_everywhere(no_cli):
    secret = "sk-ant-api03-"+"A"*40
    r = lucy_llm.start("test", "p", "", provider=secret, source="control").wait(5)
    assert r.outcome == "unavailable"
    lucy_journal.flush(2)
    dumped = dump_tables("llm_calls", "journal", "events")
    assert secret not in dumped and "A"*40 not in dumped


def test_masked_json_payload_still_parses(fake_cli):
    payload = {"line": "my password is hunter2", "q": "password hunter2", "t": "the token is abc", "k": f"key {SECRET}"}
    assert lucy_llm.call("lazy_answer", "p", json.dumps(payload), source="lazy").ok
    seen = json.loads(fake_cli.stdin_seen())
    assert set(seen) == set(payload) and "hunter2" not in json.dumps(seen) and "ghp_" not in json.dumps(seen)
    assert seen["line"] == "my password is [redacted]" and seen["t"] == "the token is [redacted]"


def test_failed_exit_masks_stderr(fake_cli):
    fake_cli.claude(f'echo "bad token {SECRET} {"y"*600}" >&2\nexit 3')
    r = lucy_llm.call("lazy_answer", "p", "{}", source="lazy")
    assert r.outcome == "failed" and "ghp_" not in r.error and len(r.error) <= 400 and r.error.startswith("bad token")


def test_accounting_row_journal_and_event(fake_cli):
    lucy_llm.call("lazy_classify", "sys", "hello", source="lazy", task="t1")
    lucy_journal.flush(2)
    with lucy_store.connect() as db:
        row = db.execute("SELECT role, provider, model, in_bytes, out_bytes, outcome, task FROM llm_calls").fetchone()
        text = db.execute("SELECT text FROM journal WHERE source='lazy' AND kind='action'").fetchone()[0]
        event = json.loads(db.execute("SELECT payload FROM events WHERE topic='llm.call'").fetchone()[0])
    assert tuple(row) == ("stateless", "claude", "haiku", 8, 3, "ok", "t1")
    assert text.startswith("llm lazy_classify claude/haiku in=8B out=3B ") and text.endswith("ms ok")
    assert event["profile"] == "lazy_classify" and event["outcome"] == "ok" and event["in_bytes"] == 8


def test_unknown_profile_and_source_raise():
    with pytest.raises(ValueError):
        lucy_llm.profile("nope")
    with pytest.raises(ValueError):
        lucy_llm.start("lazy_answer", "p", "", source="nobody")


def test_usage_groups_by_provider_model():
    now = time.time()
    with lucy_store.connect() as db, db:
        for model, ms, outcome in (("haiku", 100, "ok"), ("haiku", 300, "failed"), (None, 50, "ok"), ("haiku", 200, "ok")):
            db.execute("INSERT INTO llm_calls(at,role,provider,model,ms,in_bytes,out_bytes,outcome,task) VALUES(?,?,?,?,?,?,?,?,?)",
                       (now, "task", "claude", model, ms, 10, 5, outcome, None))
        db.execute("INSERT INTO llm_calls(at,role,provider,model,ms,in_bytes,out_bytes,outcome) VALUES(?,?,?,?,?,?,?,?)",
                   (now-90000, "task", "claude", "old", 1, 1, 1, "ok"))
    rows = lucy_llm.usage(now-3600)
    assert rows == [{"provider": "claude", "model": "haiku", "calls": 3, "ok": 2, "failed": 1, "ms_avg": 200.0, "in_bytes": 30, "out_bytes": 15},
                    {"provider": "claude", "model": None, "calls": 1, "ok": 1, "failed": 0, "ms_avg": 50.0, "in_bytes": 10, "out_bytes": 5}]
    assert [r["model"] for r in lucy_llm.usage("2d")] == ["haiku", None, "old"]


def test_available_cached(settings, fake_cli):
    assert lucy_llm.available("claude") == (True, "")
    (fake_cli.bin/"claude").unlink()
    assert lucy_llm.available("claude") == (True, "")             # within llm.availability_seconds
    lucy_llm.reset()
    assert lucy_llm.available("claude") == (False, "claude CLI not found")
    assert lucy_llm.available("nobody") == (False, "unknown provider nobody")


def test_test_runs_profile_test(fake_cli):
    r = lucy_llm.test("claude", "haiku")
    assert r.ok and (r.provider, r.model) == ("claude", "haiku")
    assert "Reply with the single word OK." in fake_cli.argv.read_text()
    lucy_journal.flush(2)
    assert col("SELECT source FROM journal WHERE kind='action'") == ["control"]


def test_lazy_answer_cap_covers_terminal_capture():
    frame = 64*1024
    assert lucy_llm.profile("lazy_answer")["max_in_bytes"] >= int(lucy_config.get("limits.terminal_capture_kb"))*1024 + frame
    assert lucy_llm.profile("lazy_answer")["max_in_bytes"] >= 576*1024


def test_profile_reads_legacy_override_without_writing(capsys):
    write_overrides({"lucytop.yaml": {"lazy": {"models": {"answer": "sonnet", "classify": "--bad"}}}})
    before = lucy_config.overrides_path().read_text()
    assert lucy_llm.profile("lazy_answer")["model"] == "sonnet"
    assert lucy_llm.profile("lazy_classify")["model"] == "haiku"           # a bad legacy value is ignored
    assert lucy_config.get("collector.floor_seconds")
    assert "ignoring override" not in capsys.readouterr().err
    assert lucy_config.overrides_path().read_text() == before
    write_overrides({"lucytop.yaml": {"lazy": {"models": {"answer": "sonnet"}}, "llm": {"profiles": {"lazy_answer": {"model": "opus"}}}}})
    assert lucy_llm.profile("lazy_answer")["model"] == "opus"              # the new key wins


def test_migrate_moves_legacy_model_override():
    legacy = {"lucytop.yaml": {"lazy": {"models": {"answer": "sonnet"}}}}
    write_overrides(legacy)
    with lucy_store.connect() as db, db:    # the version the owner's earlier change recorded
        db.execute("INSERT INTO versions(kind,version,created,body,active,metrics) VALUES('settings','1',1,?,1,?)",
                   (json.dumps(legacy), json.dumps({"keys": ["lucytop.yaml:lazy.models.answer"]})))
    assert lucy_llm.migrate() == ["lucytop.yaml:lazy.models.answer"]
    lucy_config.reset()
    assert lucy_llm.profile("lazy_answer")["model"] == "sonnet"
    mine = lucy_config.overrides(fresh=True)["lucytop.yaml"]
    assert "lazy" not in mine and mine["llm"]["profiles"]["lazy_answer"]["model"] == "sonnet"
    assert col("SELECT COUNT(*) FROM versions WHERE kind='settings'") == [2]
    assert col("SELECT text FROM journal WHERE source='control'") == [
        "lucytop.yaml:lazy.models.answer moved to lucytop.yaml:llm.profiles.lazy_answer.model"]
    assert lucy_llm.migrate() == []
    lucy_settings.undo()
    assert lucy_config.overrides(fresh=True)["lucytop.yaml"] == {"lazy": {"models": {"answer": "sonnet"}}}


def test_move_key_nothing_to_move():
    assert lucy_settings.move_key("lucytop.yaml:lazy.models.answer", "lucytop.yaml:llm.profiles.lazy_answer.model") is False
    assert not lucy_config.overrides_path().exists()


def test_role_and_needs_locked():
    for field in ("role", "needs", "timeout"):
        with pytest.raises(ValueError, match="not editable"):
            lucy_settings.set_value(f"lucytop.yaml:llm.profiles.lazy_answer.{field}", "x")
        with pytest.raises(ValueError, match="security boundary"):
            lucy_settings.check_value(f"lucytop.yaml:llm.profiles.lazy_answer.{field}", "x")


def test_profile_keys_editable_and_checked():
    key = "lucytop.yaml:llm.profiles.lazy_answer."
    assert lucy_settings.validate(key+"provider", "claude") == "claude"
    with pytest.raises(ValueError):
        lucy_settings.validate(key+"provider", "nobody")   # a registry id (codex, ollama, ...) is a valid choice
    assert lucy_settings.validate(key+"model", "claude-sonnet-4-5[1m]") == "claude-sonnet-4-5[1m]"
    assert lucy_settings.validate(key+"model", None) is None
    with pytest.raises(ValueError):
        lucy_settings.validate(key+"model", "--dangerously-skip-permissions")
    assert lucy_settings.validate(key+"fallbacks", ["claude", "claude:haiku"]) == ["claude", "claude:haiku"]
    for bad in (["claude:-x"], ["nobody"], ["claude:"]):
        with pytest.raises(ValueError):
            lucy_settings.validate(key+"fallbacks", bad)
    with pytest.raises(ValueError):
        lucy_settings.validate(key+"max_in_bytes", 100)
    assert lucy_settings.spec("lucytop.yaml:llm.profiles.typo.model") is None
    assert lucy_settings.set_value(key+"model", "sonnet")["effective"] == "sonnet"
    assert lucy_llm.profile("lazy_answer")["model"] == "sonnet"


def test_migrate_runs_at_collector_start_and_install(monkeypatch, capsys):
    import inspect
    import lucytop.core.install as lucy_install
    import lucytop.plane.collector as lucy_collector
    assert "migrate_settings()" in inspect.getsource(lucy_collector.main)
    monkeypatch.setattr(lucy_llm, "migrate", lambda: ["lucytop.yaml:lazy.models.answer"])
    lucy_collector.migrate_settings()
    assert "moved your override lucytop.yaml:lazy.models.answer" in capsys.readouterr().err
    monkeypatch.setattr(lucy_llm, "migrate", lambda: 1/0)
    lucy_collector.migrate_settings()                                       # logged, never raised
    assert "moving old overrides failed" in capsys.readouterr().err
    monkeypatch.undo()

    class Ctx:
        def __init__(self, check):
            self.check, self.lines = check, []

        def line(self, mark, *text):
            self.lines.append((mark, text))
    write_overrides({"lucytop.yaml": {"lazy": {"models": {"classify": "sonnet"}}}})
    ctx = Ctx(True)
    assert lucy_install.step_settings(ctx, {}) and not ctx.lines               # --check writes nothing
    assert "lazy" in lucy_config.overrides(fresh=True)["lucytop.yaml"]
    ctx = Ctx(False)
    assert lucy_install.step_settings(ctx, {}) and "lazy.models.classify" in ctx.lines[0][1][0]
    assert lucy_config.overrides(fresh=True)["lucytop.yaml"] == {"llm": {"profiles": {"lazy_classify": {"model": "sonnet"}}}}
    assert "step_settings" in inspect.getsource(lucy_install.install) and "step_settings" in inspect.getsource(lucy_install.upgrade)


def test_undo_of_migration_restores_hand_written_override():
    legacy = {"lucytop.yaml": {"lazy": {"models": {"answer": "sonnet"}}}}
    write_overrides(legacy)                                                 # by hand: no settings version holds it
    assert lucy_llm.migrate() == ["lucytop.yaml:lazy.models.answer"]
    assert lucy_config.overrides(fresh=True)["lucytop.yaml"] == {"llm": {"profiles": {"lazy_answer": {"model": "sonnet"}}}}
    lucy_settings.undo()
    assert lucy_config.overrides(fresh=True) == legacy
    lucy_config.reset()
    assert lucy_llm.profile("lazy_answer")["model"] == "sonnet"


def test_whole_file_save_before_migration_keeps_override():
    legacy = {"lucytop.yaml": {"lazy": {"models": {"answer": "sonnet"}}}}
    write_overrides(legacy)
    text = lucy_settings.file_text("lucytop.yaml").replace("floor_seconds: ", "floor_seconds: 1", 1)
    got = lucy_settings.set_file("lucytop.yaml", text)
    assert "llm.profiles.lazy_answer.model" in got["changed"]
    lucy_config.reset()
    assert lucy_llm.profile("lazy_answer")["model"] == "sonnet"
    mine = lucy_config.overrides(fresh=True)["lucytop.yaml"]
    assert "lazy" not in mine and mine["llm"]["profiles"]["lazy_answer"]["model"] == "sonnet"
    lucy_settings.undo()                                                    # back to the hand-written file
    assert lucy_config.overrides(fresh=True) == legacy


def test_whole_file_save_sets_new_key_itself():
    write_overrides({"lucytop.yaml": {"lazy": {"models": {"answer": "sonnet"}}}})
    text = lucy_settings.file_text("lucytop.yaml").replace(
        "lazy_answer:\n      role: stateless\n      provider: claude\n      model: null", "lazy_answer:\n      role: stateless\n      provider: claude\n      model: opus", 1)
    assert "model: opus" in text
    lucy_settings.set_file("lucytop.yaml", text)
    lucy_config.reset()
    assert lucy_llm.profile("lazy_answer")["model"] == "opus"


def test_whole_file_save_refuses_locked_profile_fields():
    base = lucy_settings.file_text("lucytop.yaml")
    for old, new in (("role: stateless", "role: task"), ("timeout: 120", "timeout: 999"), ("needs: []", "needs: [local]")):
        assert old in base
        with pytest.raises(ValueError, match="locked"):
            lucy_settings.check_file("lucytop.yaml", base.replace(old, new, 1))


def test_memory_text_needs_notools(settings, fake_cli, monkeypatch):
    """plan 29 Task 6: the memory_text profile (file summaries, memory write-ups) never runs where the model has tools."""
    assert lucy_llm.profile("memory_text")["needs"] == ["notools"]
    settings(**{"llm.profiles.memory_text.fallbacks": []})   # the local fallback (ollama) needs a server; the rule is claude's
    assert lucy_llm.check("memory_text") == []
    monkeypatch.setattr(lucy_llm.ClaudeCLI, "caps", lucy_llm.ClaudeCLI.caps-{"notools"})
    assert lucy_llm.check("memory_text") == ["claude lacks notools (needed by memory_text)"]
    r = lucy_llm.call("memory_text", "p", "{}", source="task")
    assert r.outcome == "unavailable" and "claude lacks notools" in r.error


TOKENS = "SELECT tokens_in, tokens_out, tokens_cache_read FROM llm_calls"


def test_llm_calls_token_columns(fake_cli):
    # the claude CLI's usage JSON fills the columns, and the answer is its "result"
    fake_cli.out.write_text(json.dumps({"type": "result", "result": "hello", "usage": {
        "input_tokens": 21, "output_tokens": 9, "cache_read_input_tokens": 300, "cache_creation_input_tokens": 5}}))
    r = lucy_llm.call("lazy_classify", "sys", "hi", source="lazy")
    assert r.ok and r.text == "hello" and r.usage["out_bytes"] == 5
    lucy_journal.flush(2)
    with lucy_store.connect() as db:
        assert [tuple(x) for x in db.execute(TOKENS)] == [(21, 9, 300)]
    # plain text (no usage JSON): NULL, the text untouched
    fake_cli.out.write_text("plain answer")
    r = lucy_llm.call("lazy_classify", "sys", "hi", source="lazy")
    assert r.text.strip() == "plain answer"
    lucy_journal.flush(2)
    with lucy_store.connect() as db:
        assert [tuple(x) for x in db.execute(TOKENS+" ORDER BY id")][1:] == [(None, None, None)]


def test_claude_argv_asks_for_json_usage():
    assert lucy_llm.ClaudeCLI().argv("P", None, cli="CLI")[-2:] == ["--output-format", "json"]


def test_llm_calls_gains_token_columns_on_an_existing_store():
    import sqlite3
    file = lucy_store.path()
    file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    old = sqlite3.connect(file)
    old.executescript("CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT); INSERT INTO meta VALUES('schema_version','2');"
                      "CREATE TABLE llm_calls(id INTEGER PRIMARY KEY, at REAL, role TEXT, provider TEXT, model TEXT, ms REAL,"
                      " in_bytes INTEGER, out_bytes INTEGER, outcome TEXT, task TEXT);"
                      "INSERT INTO llm_calls(at,role,provider,model,ms,in_bytes,out_bytes,outcome) VALUES(1,'task','claude','m',5,1,2,'ok');")
    old.close()
    with lucy_store.connect() as db:
        assert [tuple(x) for x in db.execute("SELECT in_bytes, tokens_in, tokens_out, tokens_cache_read FROM llm_calls")] == [(1, None, None, None)]
    with lucy_store.connect() as db:   # a second open changes nothing
        assert db.execute("SELECT COUNT(*) FROM llm_calls").fetchone()[0] == 1
