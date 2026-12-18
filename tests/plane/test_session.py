"""M5 runs without a provider, a tmux server or a login."""
import json
import threading

import pytest

from lucytop.llm import gateway
from lucytop.plane import collector, pause, session, store


def test_voice_scope_and_restricted_transport():
    assert ("session", "session.enabled") in collector.CHILDREN and "session" in collector.SCOPES
    for voice in ("lucy", "luke", "mike"):
        argv = gateway.voice_argv(voice, "system", "id", False)
        assert "-p" in argv and "--strict-mcp-config" in argv and "--restricted" in argv
        for opt in ("--input-format", "--output-format"):
            assert argv[argv.index(opt)+1] == "stream-json"
        assert argv[argv.index("--tools")+1] == ""
        assert not {"--bare", "--dangerously-skip-permissions", "--no-session-persistence"} & set(argv)
        assert "--session-id" in argv and "--resume" in gateway.voice_argv(voice, "system", "id", True)
        names = gateway.voice_tools(voice)
        assert not {"approve", "reject", "pause", "dashboard_confirm", "forget", "pin", "setting"} & set(names)
        if voice == "mike":
            assert not names
        else:
            assert "recall" in names and "PreToolUse" in argv[argv.index("--settings")+1]


def test_stream_error_wins_over_subtype_and_only_missing_session_restarts():
    with pytest.raises(session.Offline, match="login"):
        session.result(dict(type="result", subtype="success", is_error=True, result="Not logged in · Please run /login"))
    with pytest.raises(session.Missing):
        session.result(dict(type="result", subtype="error_during_execution", is_error=True,
                            errors=["No conversation found with session ID: 123"]))
    assert session.result(dict(type="result", is_error=False, result="pong")) == "pong"


def test_never_send_local_or_paused(monkeypatch):
    with store.connect() as db:
        voice = session.Voice("lucy")
        monkeypatch.setattr(gateway, "start_voice", lambda *a: pytest.fail("launched provider"))
        with pytest.raises(session.Held):
            voice.turn(db, "private", "prompt", threading.Event(), local_only=True)
        pause.on(db, "cli")
        with pytest.raises(session.Held):
            voice.turn(db, "anything", "prompt", threading.Event())


@pytest.mark.slow
def test_open_stdin_then_resume(tmp_path, monkeypatch):
    import sys
    fake = tmp_path/"claude"
    fake.write_text("""#!/usr/bin/env python3
import sys,json
sid=sys.argv[sys.argv.index('--resume' if '--resume' in sys.argv else '--session-id')+1]
for line in sys.stdin:
    got=json.loads(line)
    print(json.dumps(dict(type='result',session_id=sid,is_error=False,
        result=('again ' if '--resume' in sys.argv else '')+got['message']['content'])),flush=True)
""")
    fake.write_text(fake.read_text().replace("/usr/bin/env python3", sys.executable))
    fake.chmod(0o700)
    monkeypatch.setattr(gateway.lucy_config, "claude_cli", lambda: str(fake))
    with store.connect() as db:
        voice = session.Voice("mike")
        def send(text):
            return voice.turn(db, text, "system", threading.Event())
        try:
            assert send("a") == "a"
            pid = voice.proc.pid
            assert send("b") == "b" and voice.proc.pid == pid
            voice.close()
            assert send("c") == "again c"
        finally:
            voice.close()


@pytest.mark.parametrize("intent,dest,text", [
    ("shell", "terminal", "du -sh ~/Library"), ("lazy", "lazy", "what's eating my disk"),
    ("plan", "luke", "work out how to migrate the server"), ("act", "lucy", "empty Downloads"),
    ("task", "luke", "research projects by Friday"), ("prompt", "lucy", "@lucy compare these"),
    ("context", "mind", "the NAS is offline this week"), ("meta", "mike", "write a prompt about the week"),
    ("internal", "lucy", "pause Lucy"), ("question", "log", "what's Lucy doing?"),
    ("answer", "loop", "yes, the second one"), ("discussion", "mike", "I'm thinking we should build it"),
    ("other", "mike", "hmm")])
def test_owner_routes(intent, dest, text):
    from lucytop.plane import chat
    with store.connect() as db:
        assert chat.route(db, text) == (intent, dest)


def test_fallback_preserves_words_learns_and_never_approves(monkeypatch):
    from lucytop.plane import actions, chat
    monkeypatch.setattr(chat, "in_voice_pane", lambda *_: False)
    text = "  approve #1  "
    with store.connect() as db:
        action = actions.propose(db, "tool", "probe", "spends", "task:fake", {})
        pause.on(db, "cli")
        sent = chat.say(text, "cli")
        assert sent["to"] == ["lucy"] and "code" in sent["status"]
        assert actions.get(db, action).state == "proposed"
        with pytest.raises(ValueError):
            actions.approve(db, action, "mike")
        row = db.execute("SELECT payload,envelope FROM events WHERE id=?", (sent["ask"],)).fetchone()
        assert json.loads(row[0])["text"] == text and json.loads(row[1])["intent"] == "internal"
        assert not session.step(db, {}, threading.Event())
        chat.say("consider alternatives", "cli", intent="plan")
        assert chat.route(db, "consider alternatives") == ("plan", "luke")
        assert session.response(db, sent["ask"])["status"] == "working"


def test_context_and_task_are_anchored(monkeypatch):
    from lucytop.plane import chat
    from lucytop.knowledge.mind import loops
    monkeypatch.setattr(chat, "in_voice_pane", lambda *_: False)
    with store.connect() as db:
        got = chat.say("The archive is offline today", "cli", intent="context")
        assert session.response(db, got["ask"])["status"] == "answered"
        assert db.execute("SELECT count(*) FROM chat_out").fetchone()[0] == 0
        chat.say("Research backup options by Friday", "cli")
        assert loops.listing(db)[0]["holder"] == "session:luke"


def test_usage_threshold_priority_and_no_progress():
    from lucytop.plane import usage
    assert usage.choose({"mike": .5, "lucy": .8}, 1) == "lucy"
    assert usage.choose({"mike": .5, "lucy": .8}, 0) is None
    assert usage.choose({"mike": .5, "lucy": .8}, 0, owner="mike") == "mike"
    assert usage.choose({"lucy": 1, "luke": .6}, 1, addressed="luke") == "luke"
    busy = [{"id": i, "kind": "idea.link" if i%2 else "deliver"} for i in range(60)]
    assert not usage.stuck(busy, 3)
    assert usage.stuck([{"id": i, "kind": "deliver"} for i in range(3)], 3) == [0, 1, 2]


def test_hear_and_murmur_replay(monkeypatch):
    from lucytop.plane import usage
    monkeypatch.setattr(gateway, "start_voice", lambda *a: pytest.fail("model on hear"))
    with store.connect() as db:
        ask = store.publish(db, "stream.owner", "owner", {"text":"follow"}, src="owner:cli")
        store.publish(db, "sub", "mike", {"participant":"lucy", "topic":"conv/7", "level":"murmur"}, cause=ask)
        store.publish(db, "utterance", "luke", {"text":"A relevant contribution"}, cause=ask, conversation="7")
        usage.listen(db)
        rows = db.execute("SELECT payload FROM events WHERE topic='attend'").fetchall()
        assert [json.loads(r[0])["participant"] for r in rows] == ["lucy"]
        usage.listen(db)
        assert db.execute("SELECT count(*) FROM events WHERE topic='attend'").fetchone()[0] == 1


def test_one_scheduled_reply_with_origin_and_idea(monkeypatch):
    from lucytop.plane import chat
    from lucytop.storage import relay
    monkeypatch.setattr(chat, "in_voice_pane", lambda *_: False)
    class Fake:
        def turn(self, db, text, system, stop, **kw):
            assert text.endswith("@luke  make a plan")
            kw["receive"]({"type":"assistant", "message":{"content":[{"type":"text", "text":"Choose a copy."}]}})
            return 'Choose a copy.\n```yaml\nideas:\n- new: {text: "Backups protect the archive", about: ["job:storage"]}\n```'
    with store.connect() as db:
        got = chat.say("@luke  make a plan", "cli")
        assert session.step(db, {"luke":Fake()}, threading.Event())
        reply = session.response(db, got["ask"])
        assert reply["origin"] == "luke" and reply["answer"] == "Choose a copy."
        assert db.execute("SELECT count(*) FROM responses WHERE ask=?", (got["ask"],)).fetchone()[0] == 1
        relay.drain(db)
        log = relay.log_of(db)
        assert log.query(kind="schedule")[0]["body"]["chosen"] == "luke"
        assert log.query(kind="idea.form")[0]["src"] == "session:luke"
        assert log.query(kind="response", src="session:mike")[0]["rev"] == 2


def test_hosted_handoff_pauses_and_only_its_host_can_deliver(monkeypatch):
    from lucytop.plane import chat, handoff
    from lucytop.storage import relay
    monkeypatch.setattr(chat, "in_voice_pane", lambda *_: False)
    class Luke:
        def turn(self, db, *args, **kw):
            monkeypatch.setenv("LUCY_HOSTED", "1")
            handoff.save("sample", "One plan\n- [ ] compare\n")
            handoff.handoff("Compare two copies", "Verify result", "sample", sender="CC")
            return "Sent to Lucy."
    class Lucy:
        def turn(self, db, text, *args, **kw):
            assert "Compare two copies" in text and "approval" in text
            return "Same size."
    with store.connect() as db:
        stop = threading.Event()
        sent = chat.say("@luke plan a comparison", "cli")
        assert session.step(db, {"luke":Luke()}, stop)
        assert not handoff.pending(db)
        pause.on(db, "cli")
        assert not session.step(db, {}, stop)
        pause.off(db, "cli")
        assert session.step(db, {"lucy":Lucy()}, stop)
        assert not session.step(db, {}, stop)
        relay.drain(db)
        rows = relay.log_of(db).query(conversation=str(sent["thread"]), kind="schedule")
        assert [r["body"]["chosen"] for r in rows] == ["lucy", "luke"]


def test_restart_does_not_repeat_an_uncertain_act(monkeypatch):
    from lucytop.plane import chat
    monkeypatch.setattr(chat, "in_voice_pane", lambda *_: False)
    with store.connect() as db:
        sent = chat.say("clean the desk", "cli")
        with db:
            db.execute("UPDATE chat_out SET state='delivering'")
        session.recover(db)
        assert not session.step(db, {}, threading.Event())
        assert session.response(db, sent["ask"])["status"] == "needs_you"


def test_terminal_lazy_and_local(monkeypatch):
    from lucytop.plane import chat
    from lucytop.lucy import mcp
    from lucytop.knowledge import stacks
    monkeypatch.setattr(chat, "in_voice_pane", lambda *_: False)
    seen = []
    monkeypatch.setattr(mcp, "lazy_put", lambda line: seen.append(line) or "in terminal")
    monkeypatch.setattr(mcp, "lazy_request", lambda line, draft: seen.append((line,draft)) or "in lazy")
    with store.connect() as db:
        for text in ("$ ls -a", "?? list all files"):
            chat.say(text, "cli")
            assert session.step(db, {}, threading.Event())
        assert seen == ["ls -a", ("list all files", True)]
        monkeypatch.setattr(gateway, "_fenced", lambda a,b: True)
        got = chat.say("local text", "cli")
        row = db.execute("SELECT envelope FROM events WHERE id=?", (got["ask"],)).fetchone()
        assert json.loads(row[0])["local_only"]
        assert not session.step(db, {}, threading.Event())


def test_tool_breaker_and_owner_resume(monkeypatch, settings):
    from lucytop.plane import chat
    from lucytop.lucy import mcp
    from lucytop.storage import relay
    settings(session__breaker=2)
    monkeypatch.setattr(chat, "in_voice_pane", lambda *_: False)
    ran = []
    def recall():
        ran.append(1)
        return "Same outcome."
    class Lucy:
        def turn(self, db, *args, **kw):
            for _ in range(3):
                assert mcp._on_bus(recall,{}) == "Same outcome."
            assert "progress" in mcp._on_bus(recall,{})
            return "No change."
    with store.connect() as db:
        stop = threading.Event()
        got = chat.say("@lucy compare these", "cli")
        monkeypatch.setenv("LUCY_PANE","C")
        monkeypatch.setenv("LUCY_HOSTED","1")
        assert "Error:" in mcp._on_bus(recall,{})
        assert session.step(db, {"lucy":Lucy()}, stop)
        assert len(ran) == 3
        reply = session.response(db, got["ask"])
        assert len(reply["more"]["tools"]) == 3 and reply["status"] == "needs_you"
        assert "resume-loop" in reply["answer"]
        with pytest.raises(ValueError):
            session.resume(db, got["thread"], by="mike")
        session.resume(db, got["thread"], by="cli")
        assert db.execute("SELECT state FROM chat_out WHERE event=?", (got["ask"],)).fetchone()[0] == "pending"
        relay.drain(db)
        log = relay.log_of(db)
        assert len(log.query(kind="breaker.tripped")) == 1
        for call in log.query(kind="tool.call"):
            assert len(log.query(kind="response",cause=call["id"])) == 1


def test_meta_result_is_a_proposal(monkeypatch):
    from lucytop.plane import actions, chat
    monkeypatch.setattr(chat, "in_voice_pane", lambda *_: False)
    class Mike:
        def turn(self, *args, **kwargs):
            return "Use only quoted records."
    with store.connect() as db:
        sent = chat.say("Write a prompt to check disk use", "cli")
        assert session.step(db, {"mike":Mike()}, threading.Event())
        reply = session.response(db, sent["ask"])
        assert reply["changes"][0]["draft"]
        assert [(a.kind, a.state) for a in actions.listing(db)] == [("draft","proposed")]


def test_idle_wake_yields_to_owner_and_replays_without_model(monkeypatch):
    from lucytop.plane import chat, initiative, usage
    from lucytop.storage import relay
    from lucytop.knowledge import dream
    monkeypatch.setattr(chat, "in_voice_pane", lambda *_: False)
    monkeypatch.setattr(dream, "idle", lambda **kw:(True, "idle"))
    heard = []
    class Fake:
        def turn(self, db, text, *args, **kw):
            heard.append(text.splitlines()[-1])
            if len(heard) > 1:
                assert initiative.in_turn("lucy", db) or initiative.in_turn("luke", db)
            return "Done."
    with store.connect() as db:
        chat._table(db)
        usage.start(db)
        store.publish(db, "mind.surprise", "librarian", {"wake":True, "felt":.9, "why":"Synthetic hot disk"})
        usage.listen(db)
        usage.meter(db, "lucy", {"type":"rate_limit_event", "rate_limit_info":{"utilization":1}})
        stop = threading.Event()
        voices = {k:Fake() for k in ("mike", "luke", "lucy")}
        assert not session.step(db, voices, stop)
        chat.say("@mike hello", "cli")
        assert session.step(db, voices, stop)
        assert heard == ["@mike hello"]
        usage.meter(db, "lucy", {"type":"rate_limit_event", "rate_limit_info":{"utilization":0}})
        pause.on(db, "cli")
        assert not session.step(db, voices, stop)
        pause.off(db, "cli")
        assert session.step(db, voices, stop)
        assert len(heard) == 2 and "initiative" in heard[1]
        assert not any(initiative.in_turn(v, db) for v in ("lucy","luke"))
        relay.drain(db)
        rows = relay.log_of(db).query(kind="schedule")
        assert len(rows) >= 2 and all(usage.replay(r["body"]) == r["body"]["chosen"] for r in rows)


def test_answer_correlates_and_retention_keeps_pending_owner_line(monkeypatch):
    from lucytop.plane import chat
    from lucytop.storage import relay
    monkeypatch.setattr(chat, "in_voice_pane", lambda *_: False)
    class Mike:
        def turn(self, db, text, *args, **kwargs):
            assert text.endswith("@mike help with this")
            return "Which folder?"
    with store.connect() as db:
        got = chat.say("@mike help with this","cli")
        relay.drain(db)
        with db:
            db.execute("DELETE FROM events WHERE id=?", (got["ask"],))
        assert session.step(db, {"mike":Mike()}, threading.Event())
        reply = session.response(db, got["ask"])
        assert reply["status"] == "needs_you"
        chat.say("The second one", "cli", intent="answer")
        assert session.response(db, reply["next"]["ask"])["answer"] == "The second one"


@pytest.mark.slow
def test_supervised_host_has_its_own_lock_and_heartbeat(monkeypatch):
    import os
    import subprocess
    from lucytop.plane import chat, service
    from tests.helpers import until
    assert not any(os.path.isfile(os.path.join(d, "claude")) and "sandbox" not in d for d in os.environ["PATH"].split(os.pathsep))
    argv = service.argv("session")
    with store.connect() as db:
        pause.on(db, "cli")
        child = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                 start_new_session=True)
        try:
            assert until(lambda: session.online(db) or child.poll() is not None)
            assert child.poll() is None, child.stderr.read(1500)
            assert collector.lock("session") is None
            assert subprocess.run(argv, timeout=15).returncode == 0
            child.kill()
            child.wait(10)
            assert not session.online(db)
            monkeypatch.setattr(chat, "in_voice_pane", lambda *_: False)
            got = chat.say("@luke plan a backup", "cli")
            assert got["to"] == ["luke"] and "routed by code" in got["status"]
        finally:
            if child.poll() is None:
                child.terminate()
                child.wait(10)
            child.stderr.close()


def test_synthetic_route_variants():
    from lucytop.plane import chat
    examples = {
        "shell": ["pwd","ls -la","git log","$ echo hello","cd /tmp"],
        "lazy": ["?? show files","give me a command to find X","draft a command for date","write a shell command to count","what is eating disk"],
        "act": ["Open the folder","check status","please copy file A","find these notes","restart my demo"],
        "plan": ["design a network","plan a move","outline the steps","figure out a route","help me plan this"],
        "internal": ["approve #1","reject #5","resume Lucy","pause Luke","forget that idea"],
        "meta": ["create a prompt","draft a prompt for Mike","write a prompt for Luke","generate a prompt","explain_self"],
        "context": ["FYI the bridge is closed","My desk is blue","Remember this fact","context the demo is ready","note that the switch moved"],
        "task": ["task sort slides","schedule a check","remind me tomorrow","review the disk by Friday","every hour read the status"],
        "prompt": ["@mike hello","@luke give me advice","@lucy investigate","summarize the changes","translate this word"],
        "question": ["status","what is going on","who is working","which tasks ran","are there decisions"],
        "answer": ["yes","no","yep","the first one","the last one"],
        "discussion": ["maybe later","let's discuss storage","I think so","what if it breaks","hello"],
        "other": ["hmm","...","well then","interesting","indeed"]}
    with store.connect() as db:
        assert set(examples) == set(chat.ROUTES)
        assert not [(line, kind, chat.route(db,line)) for kind, lines in examples.items() for line in lines
                    if chat.route(db,line)[0] != kind]


def test_gauges_and_named_dials():
    from lucytop.knowledge import self as identity, signals
    from lucytop.plane import usage
    with store.connect() as db:
        usage.meter(db, "luke", {"type":"result", "usage":{"input_tokens":20,"output_tokens":7}})
        usage.meter(db, "luke", {"type":"rate_limit_event", "rate_limit_info":{"utilization":.75}})
        gauges = signals.session(db)
        assert gauges["tokens_today"]["luke"] == 27 and gauges["remaining"] == .25
        assert "Act light" in identity.command(db, ["show"])
        assert "tokens_today" in identity.command(db, ["gauges"])


def test_hosted_mcp_boundary_refuses_private_results_and_lost_turn(monkeypatch):
    from lucytop.lucy import mcp
    from lucytop.plane import turns
    monkeypatch.setenv("LUCY_HOSTED","1")
    monkeypatch.setenv("LUCY_PANE","C")
    def recall():
        return {"hits":[{"id":"private", "text":"do not export this", "local_only":True}]}
    with store.connect() as db:
        ask = store.publish(db, "stream.owner", "owner", {"text":"Look up a word"}, src="owner:cli")
        turn = store.publish(db, "deliver", "lucytop", {"of":"say","text":"Look up a word"}, cause=ask,
                             src="session:host", dst="session:lucy", conversation="1")
        with db:
            turns.put(db, "host.lucy", turn, ask=True)
        assert mcp._on_bus(recall, {}) == "Error: kept local"
        assert not db.execute("SELECT 1 FROM events WHERE payload LIKE '%do not export this%'").fetchone()
        pause.on(db, "cli")
        assert "paused" in mcp._on_bus(recall, {})
        assert "events" not in gateway.voice_tools("lucy")


def test_failed_engine_turn_is_answered_without_fabricating_a_tool_outcome(monkeypatch):
    from lucytop.plane import chat
    from lucytop.storage import relay
    monkeypatch.setattr(chat, "in_voice_pane", lambda *_: False)
    class Offline:
        def turn(self,*args,**kwargs):
            raise session.Offline("Voice needs a login")
    with store.connect() as db:
        got = chat.say("@mike hello","cli")
        assert session.step(db, {"mike":Offline()}, threading.Event())
        assert session.response(db, got["ask"])["status"] == "failed"
        relay.drain(db)
        log = relay.log_of(db)
        delivery = log.query(kind="deliver")[0]
        assert log.query(kind="response",cause=delivery["id"])[0]["body"]["status"] == "failed"
        assert not log.query(kind="tool.result")


def test_stale_rate_window_and_scheduled_heartbeats(monkeypatch):
    from lucytop.plane import usage
    with store.connect() as db:
        usage.meter(db, "lucy", {"type":"rate_limit_event", "rate_limit_info":{"status":"allowed_warning"}})
        assert usage.remaining(db) < .2
        usage.meter(db, "luke", {"type":"rate_limit_event", "rate_limit_info":{"status":"allowed"}})
        assert usage.remaining(db) < .2
        usage.meter(db, "mike", {"type":"rate_limit_event", "rate_limit_info":{"utilization":1, "resetsAt":1}})
        assert usage.remaining(db) == 1


def test_response_projection_joins_outbox_commit_and_rebuilds_after_retention():
    from lucytop.storage import relay
    with store.connect() as db:
        ask = store.publish(db, "stream.owner", "owner", {"text":"Which example?"}, src="owner:cli")
        store.publish(db,"response","luke",{"status":"working"},cause=ask,commit=False)
        db.rollback()
        with pytest.raises(ValueError):
            session.response(db,ask)
        for status in ("working","answered"):
            store.publish(db,"response","luke",{"status":status},cause=ask)
            assert session.response(db,ask)["status"] == status
        relay.drain(db)
        with db:
            db.execute("DELETE FROM events WHERE id<=?",(ask+2,))
            db.execute("DROP TABLE responses")
    from contextlib import closing
    with closing(store.open_db()) as db:
        assert session.response(db,ask) == {"status":"answered"}


def test_murmur_never_copies_an_idea_marked_local_in_its_body():
    from lucytop.plane import usage
    from lucytop.knowledge.mind import api
    with store.connect() as db:
        usage.start(db)
        api.form(db, "The sample is private.", src="owner:cli", about=["job:demo"], source=["owner:cli"], local_only=True)
        usage.listen(db)
        assert not db.execute("SELECT 1 FROM events WHERE topic='mind.now' AND payload LIKE '%sample is private%'").fetchone()


def test_explicit_corrections_keep_owner_lineage_and_generalize_locally(monkeypatch, settings):
    from lucytop.plane import chat
    from lucytop.storage import relay
    monkeypatch.setattr(chat, 'in_voice_pane', lambda *_: False)
    settings(session__route_examples=8, session__route_similarity=.6)
    original = '  Consider archive migration alternatives  '
    unseen = 'Consider archive migration options'
    with store.connect() as db:
        pause.on(db, 'cli')
        assert chat.route(db, unseen) == ('other', 'mike')
        sent = chat.say(original, 'cli', intent='plan')
        row = db.execute('SELECT payload FROM events WHERE id=?', (sent['ask'],)).fetchone()
        body = json.loads(row[0])
        assert body['text'] == original and body['correction'] == 'plan'
        refs = json.loads(db.execute('SELECT refs FROM record.journal WHERE id=?', (body['journal'],)).fetchone()[0])
        assert refs['correction'] == 'plan' and refs['door'] == 'cli'
        relay.drain(db)
        kept = relay.log_of(db).query(kind='say', limit=1)[0]
        assert kept['body']['correction'] == 'plan' and kept['intent'] == 'plan'
    with store.connect() as db:
        assert chat.route(db, unseen) == ('plan', 'luke')
        auto = chat.say(unseen, 'cli')
        assert 'correction' not in json.loads(db.execute('SELECT payload FROM events WHERE id=?', (auto['ask'],)).fetchone()[0])
        assert chat.route(db, 'Consider archive migration choices') == ('plan', 'luke')
        chat.say(original, 'cli', intent='discussion')
        assert chat.route(db, unseen) == ('discussion', 'mike')
        assert chat.route(db, '$ consider archive migration') == ('shell', 'terminal')
        assert chat.route(db, '@lucy consider archive migration') == ('prompt', 'lucy')
        assert chat.route(db, 'approve #1') == ('internal', 'lucy')
        assert chat.route(db, original) == ('discussion', 'mike')
        # The automatic prediction must not become another training example.
        with db:
            db.execute("UPDATE record.journal SET refs='{}' WHERE json_extract(refs,'$.correction') IS NOT NULL")
        assert chat.route(db, unseen) == ('other', 'mike')


def test_correction_window_excludes_local_forgotten_and_automatic_lines(monkeypatch, settings):
    from lucytop.plane import chat
    monkeypatch.setattr(chat, 'in_voice_pane', lambda *_: False)
    settings(session__route_examples=2)
    with store.connect() as db:
        pause.on(db, 'cli')
        chat.say('consider archive migration alternatives', 'cli', intent='plan')
        assert chat.route(db, 'consider archive migration options') == ('plan', 'luke')
        chat.say('hmm', 'cli')
        chat.say('well then', 'cli')
        assert chat.route(db, 'consider archive migration options') == ('plan', 'luke')
        chat.say('weigh the sample choices', 'cli', intent='plan')
        chat.say('retain the sample details', 'cli', intent='context')
        assert chat.route(db, 'consider archive migration options') == ('other', 'mike')
        chat.say('consider archive migration alternatives', 'cli', intent='plan')
        with db:
            db.execute("UPDATE record.journal SET refs=json_set(refs,'$.local_only',json('true')) WHERE json_extract(refs,'$.correction') IS NOT NULL")
        assert chat.route(db, 'consider archive migration options') == ('other', 'mike')
        with db:
            db.execute("UPDATE record.journal SET text='forgotten',refs='{}'")
        assert chat.route(db, 'consider archive migration options') == ('other', 'mike')


@pytest.mark.slow
def test_forget_removes_routing_example_without_an_extra_cache(monkeypatch):
    from lucytop.plane import chat
    from lucytop.knowledge import erase
    monkeypatch.setattr(chat, 'in_voice_pane', lambda *_: False)
    words = 'consider archive migration alternatives'
    with store.connect() as db:
        pause.on(db, 'cli')
        chat.say(words, 'cli', intent='plan')
        assert chat.route(db, 'consider archive migration options') == ('plan', 'luke')
    erase.erase([], texts=[words], by='cli')
    with store.connect() as db:
        assert chat.route(db, 'consider archive migration options') == ('other', 'mike')
        assert chat.route(db, words) == ('other', 'mike')
        # Hash-only overrides from before source tracking remain compatible.
        with db:
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ('route.'+chat.digest(words), json.dumps('plan')))
        assert chat.route(db, words) == ('plan', 'luke')


def test_corrections_do_not_train_from_voice_or_ambiguous_examples(monkeypatch):
    from lucytop.plane import chat
    monkeypatch.setattr(chat, 'in_voice_pane', lambda *_: False)
    with store.connect() as db:
        pause.on(db, 'cli')
        chat.say('consider archive migration alternatives', 'cli', intent='plan')
        chat.say('consider archive migration costs', 'cli', intent='discussion')
        assert chat.route(db, 'consider archive migration options') == ('other', 'mike')
        with db:
            db.execute("UPDATE record.journal SET source='lucy-claude'")
        assert chat.route(db, 'consider archive migration choices') == ('other', 'mike')


def test_small_owner_correction_set_helps_separate_synthetic_phrasings(monkeypatch):
    from lucytop.plane import chat
    monkeypatch.setattr(chat, 'in_voice_pane', lambda *_: False)
    examples = [
        ('consider archive migration alternatives', 'consider archive migration options', 'plan', 'luke'),
        ('retain sample archive inventory', 'retain sample archive contents', 'context', 'mind'),
        ('reflect upon sample prompt choices', 'reflect upon sample prompt variants', 'meta', 'mike')]
    with store.connect() as db:
        pause.on(db, 'cli')
        assert all(chat.route(db, unseen) == ('other', 'mike') for _, unseen, _, _ in examples)
        for text, _, kind, _ in examples:
            chat.say(text, 'cli', intent=kind)
    with store.connect() as db:
        assert all(chat.route(db, unseen) == (kind, to) for _, unseen, kind, to in examples)


@pytest.mark.parametrize('kind,to', [('shell','terminal'), ('act','lucy'), ('internal','lucy')])
def test_fuzzy_correction_never_promotes_ambiguous_input_to_control(monkeypatch, kind, to):
    from lucytop.plane import chat
    monkeypatch.setattr(chat, 'in_voice_pane', lambda *_: False)
    with store.connect() as db:
        pause.on(db, 'cli')
        chat.say('delete the draft', 'cli', intent=kind)
        assert chat.route(db, 'maybe delete the draft') == ('discussion', 'mike')
        assert chat.route(db, 'delete the draft') == (kind, to)
        assert chat.route(db, 'maybe delete the draft', override=kind) == (kind, to)


def test_correction_ids_survive_background_entries_and_malformed_refs(monkeypatch):
    from lucytop.plane import chat, journal
    monkeypatch.setattr(chat, 'in_voice_pane', lambda *_: False)
    with store.connect() as db:
        pause.on(db, 'cli')
        chat.say('consider archive migration alternatives', 'cli', intent='plan')
        ids = store._get_meta(db, 'route.corrections')
        with db:
            for i in range(1000):
                journal.record_now(db, 'collector', 'finding', 'synthetic background '+str(i))
        assert store._get_meta(db, 'route.corrections') == ids
        assert chat.route(db, 'consider archive migration options') == ('plan', 'luke')
        with db:
            db.execute('UPDATE record.journal SET refs=? WHERE id=?', ('{broken', ids[0]))
        assert chat.route(db, 'consider archive migration options') == ('other', 'mike')
