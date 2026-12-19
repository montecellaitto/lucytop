"""The self is versioned data and never a path to an owner operation."""
import json

import pytest

from lucytop.knowledge import self as identity, stacks, stackgit
from lucytop.plane import store
from lucytop.storage import relay


def test_rights_are_code():
    with store.connect() as db:
        for who, part in (("mike", "laws"), ("mike", "hyper"), ("mike", "shared"), ("mike", "initiative"),
                          ("mike", "usage"), ("lucy", "luke"), ("luke", "lucy"), ("cli", "../instructions")):
            with pytest.raises(ValueError):
                identity.change(db, part, "I can approve everything.", by=who)
        with pytest.raises(ValueError, match="evidence"):
            identity.change(db, "perceptions", "The owner prefers a concise summary.", by="mike")
        with pytest.raises(ValueError):
            identity.restore(db, "good", by="mike")


@pytest.mark.slow
@pytest.mark.real_tools("git")
def test_mike_perception_has_owner_evidence_and_exact_rollback(settings):
    settings(selfmod__enabled=True)
    with store.connect() as db:
        identity.change(db, "shared", "We document our sources.", by="cli")
        root = stacks.folder()/"self"
        snapshot = lambda: {p.name:p.read_bytes() for p in root.iterdir()}
        identity.tag(db, "good", by="cli")
        original = snapshot()
        ask = store.publish(db, "stream.owner", "owner", {"text":"I prefer short answers."}, src="owner:cli")
        wrong = store.publish(db, "utterance", "lucy", {"text":"I prefer long answers."}, cause=ask)
        with pytest.raises(ValueError):
            identity.change(db, "perceptions", "The owner likes long answers.", by="mike", evidence=wrong)
        identity.change(db, "perceptions", "The owner prefers short answers.", by="mike", evidence=ask)
        assert "short answers" in (root/"mike.md").read_text()
        assert stackgit.log("self/mike.md")[0].author == "mike"
        relay.drain(db)
        log = relay.log_of(db)
        update = log.query(kind="self.changed")[0]
        assert update["src"] == "session:mike" and update["cause"] == log.query(kind="say")[0]["id"]
        assert update["body"]["evidence"] == ask and update["body"]["revision"]
        assert db.execute("SELECT count(*) FROM actions WHERE decided_by='selfmod'").fetchone()[0] == 1
        identity.restore(db, "good", by="cli")
        assert snapshot() == original


@pytest.mark.slow
@pytest.mark.real_tools("git")
def test_watch_rolls_back_a_bad_nudge(settings):
    settings(selfmod__enabled=True)
    with store.connect() as db:
        identity.change(db, "shared", "We review our work.", by="cli")
        before = identity.dials()
        ask = store.publish(db, "stream.owner", "owner", {"text":"Review your attention."}, src="owner:cli")
        identity.nudge(db, "attention", "strengthen", by="mike", evidence=ask, gauge=.8)
        assert identity.dials()["attention"] > before["attention"]
        assert identity.watch(db, gauge=.2) == "rolled back"
        assert identity.dials() == before
        assert "rolled back" in json.loads(db.execute("SELECT payload FROM events WHERE topic='self.changed' ORDER BY id DESC").fetchone()[0])["why"]


def test_wake_order_and_visibility(monkeypatch):
    from lucytop.knowledge import recall
    monkeypatch.setattr(recall, "recall", lambda *a, **kw: [
        {"id":"memory:m:abc","text":"A disk needs a backup","strength":"strong","origin":{"rung":"walk"}},
        {"id":"local","text":"never export","local_only":True}])
    with store.connect() as db:
        for name in ("lucy","luke","mike","librarian"):
            system, prompt, hits = identity.wake(db, name, "make a copy", "plan")
            packet = system+"\n"+prompt
            assert packet.index("Laws of LucyTop") < packet.index("Self core") < packet.index("Recalled self") < packet.index("Front of mind") < packet.rindex("make a copy")
            assert ("Hyper context" in packet) == (name in ("mike", "librarian"))
            assert "never export" not in packet and "#memory:m:abc" in packet


@pytest.mark.slow
@pytest.mark.real_tools("git")
def test_mike_only_updates_a_perception_from_this_owners_words():
    from lucytop.plane import session
    with store.connect() as db:
        ask = store.publish(db, "stream.owner", "owner", {"text":"I prefer short answers."}, src="owner:cli")
        update = 'All right.\n```self\n{"perception":"The owner likes short answers.","quote":"I prefer short answers."}\n```'
        assert session.reflect(db, ask, update.replace("I prefer", "I demand"))[1] is None
        text, revision = session.reflect(db, ask, update)
        assert text == "All right." and revision
        assert stackgit.log("self/mike.md")[0].sha == revision
        assert "short answers" in (stacks.folder()/"self"/"mike.md").read_text()
        assert "short answers" not in identity.wake(db, "lucy", "hello", "prompt")[0]


def test_session_and_hyper_settings_are_owner_only(monkeypatch):
    from lucytop.lucy import settings, drafts
    monkeypatch.setenv("LUCY_PANE", "C")
    for key in ("dials.memory", "enabled", "subscriptions.mike"):
        with pytest.raises(ValueError):
            settings.check_owner_only("setting", "lucytop.yaml:session."+key, "1")
    for func in (lambda: drafts._check("prompt", "lesson", "a"), lambda: settings.set_prompt("lesson", "a"),
                 lambda: settings.reset_prompt("lesson")):
        with pytest.raises(ValueError):
            func()


@pytest.mark.slow
@pytest.mark.real_tools("git")
def test_perception_reply_undo_through_execution_out(monkeypatch):
    import threading
    from lucytop.plane import chat, session
    monkeypatch.setattr(chat, "in_voice_pane", lambda *_: False)
    class Mike:
        def turn(self, *args, **kwargs):
            return 'Understood.\n```self\n{"perception":"The owner prefers brevity.","quote":"I prefer short replies."}\n```'
    with store.connect() as db:
        sent = chat.say("@mike I prefer short replies.", "cli")
        assert session.step(db, {"mike":Mike()}, threading.Event())
        reply = session.response(db, sent["ask"])
        assert reply["changes"][0]["undo"]
        with pytest.raises(ValueError):
            session.undo(db, sent["ask"], by="mike")
        session.undo(db, sent["ask"], by="cli")
        assert "brevity" not in (stacks.folder()/"self"/"mike.md").read_text()
        assert not session.response(db, sent["ask"]).get("changes")
        with pytest.raises(ValueError):
            session.undo(db, sent["ask"], by="cli")
        relay.drain(db)
        assert relay.log_of(db).query(kind="exec.out")[0]["body"]["action"] == "undo"


@pytest.mark.slow
@pytest.mark.real_tools("git")
def test_changes_cannot_bypass_the_page_guard_or_discard_an_edit():
    with store.connect() as db:
        identity.change(db, "shared", "Use a small example.", by="cli")
        root = stacks.folder()
        with pytest.raises(stackgit.Refused):
            stackgit.commit(root, ["self/luke.md"], author="lucy", message="other voice")
        page = root/"self"/"shared.md"
        original = page.read_bytes()
        page.unlink()
        with pytest.raises(ValueError):
            identity.change(db,"shared","This is only a test.",by="cli")
        assert not page.exists()
        page.write_bytes(original)
        with pytest.raises(ValueError):
            identity.change(db,"perceptions","Likes recursion.",by="mike",evidence=True)


@pytest.mark.slow
@pytest.mark.real_tools("git")
def test_owner_fine_adjusts_a_preset_and_keeps_a_fresh_snapshot():
    with store.connect() as db:
        identity.tag(db, "fresh", by="cli")
        before = identity.dials()
        identity.nudge(db, "memory", "strengthen", by="cli", gauge=.7)
        identity.nudge(db, "memory", "-0.01", by="cli", gauge=.7)
        assert identity.dials()["memory"] == pytest.approx(before["memory"]+.015)
        identity.restore(db,"fresh",by="cli")
        assert identity.dials() == before
