"""Live views in the leaf pane (plan 36 T8; design 28 §2.3): generated Markdown under <data folder>/views/, rewritten on
bus events only (never a timer, no model call): config in motion, plan progress, system diagrams and the mind."""
import inspect
import os
import stat
import threading

import lucytop.core.config as lucy_config
import lucytop.plane.handoff as handoff
import lucytop.plane.pause as lucy_pause
import lucytop.plane.store as store
import lucytop.plane.views as views

PLAN = "# Tidy the logs\n\n- [ ] read the Logs pane\n- [ ] draft a prompt change\n- [x] ask the owner\n"


def events_from(*items):
    """A subscribe() stand-in: yields the given events, then ends (as a stopped subscription does)."""
    seen = []
    def subscribe(patterns, stop=None, **kw):
        seen.append(list(patterns))
        for item in items:
            yield item
    subscribe.seen = seen
    return subscribe


def test_plan_progress_mermaid_states():
    handoff.save("tidy", PLAN)
    with store.connect() as db:
        handoff._set_state(db, "tidy", 1, "running")
        handoff._set_state(db, "tidy", 2, "handed")
        db.commit()
        text = views.plan_text("tidy", db)
    assert "```mermaid" in text and "flowchart TD" in text
    assert 's1["1. read the Logs pane"]:::running' in text and "s2" in text and ":::handed" in text and ":::done" in text
    assert "s1 --> s2" in text and "s2 --> s3" in text
    for state in handoff.STATES:
        assert f"classDef {state} " in text
    assert "- [x] 3. ask the owner — done" in text and "- [ ] 1. read the Logs pane — running" in text


def test_views_rewritten_on_event_not_timer():
    handoff.save("tidy", PLAN)
    path = views.folder()/"console-plans"/"tidy.md"
    sub = events_from()
    views.subscribe(threading.Event(), subscribe=sub)        # start: every view written once
    assert path.exists() and "waiting" in path.read_text()
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert set(sub.seen[0]) >= {"plan.handoff", "plan.result", "pause.on", "pause.off", "settings.changed"}
    for name in ("console-config.md", "console-system.md", "console-mind.md"):
        assert (views.folder()/name).exists()
    with store.connect() as db:
        handoff._set_state(db, "tidy", 1, "done")
        db.commit()
    assert "1. read the Logs pane — waiting" in path.read_text()     # a state change alone rewrites nothing
    views.subscribe(threading.Event(), subscribe=events_from({"id": 9, "topic": "plan.result", "payload": {"plan": "tidy"}}),
                    initial=False)
    assert "1. read the Logs pane — done" in path.read_text()       # the event rewrote it
    src = inspect.getsource(views)
    assert "Timer(" not in src and "sleep(" not in src and "lucy_llm" not in src and "gateway" not in src


def test_held_handoffs_shown_and_rewritten_on_pause_events():
    handoff.save("tidy", PLAN)
    handoff.handoff("read the logs", "tidy them", "tidy", 1, sender="CC")
    with store.connect() as db:
        lucy_pause.on(db, "test")
    views.subscribe(threading.Event(), subscribe=events_from({"id": 3, "topic": "pause.on", "payload": {}}), initial=False)
    text = (views.folder()/"console-plans"/"tidy.md").read_text()
    assert "1 handoff(s) held for Lucy" in text and "paused (F12)" in text
    with store.connect() as db:   # views never deliver: Lucy's watcher is the one delivery path
        assert handoff.pending(db)


def test_config_in_motion_and_system_and_mind():
    with store.connect() as db:
        store.publish(db, "settings.changed", "control", {"key": "ui.control.refresh_seconds", "value": 3})
        store.publish(db, "llm.call", "lazy", {"role": "lazy"})
        db.commit()
        config = views.config_text(db)
        system = views.system_text(db)
    assert "ui.control.refresh_seconds" in config
    assert "```mermaid" in system and "control" in system and "settings.changed" in system
    for profile in lucy_config.get("llm.profiles"):
        assert profile in system
    mind = views.mind_text()
    assert "mind.md" in mind and "thoughts.md" in mind   # linked, never rewritten


def test_plan_29_views_are_linked_never_written():
    """final review I-2: views/mind.md and views/thoughts.md belong to the librarian's mind loop."""
    views.write_all()   # makes the private folders as the console does
    graph, stream = views.folder()/"mind.md", views.folder()/"thoughts.md"
    graph.write_text("OWNER GRAPH\n")
    stream.write_text("OWNER STREAM\n")
    views.subscribe(threading.Event(), subscribe=events_from({"id": 1, "topic": "mind.step", "payload": {}},
                                                             {"id": 2, "topic": "episode.ended", "payload": {}}))
    assert graph.read_text() == "OWNER GRAPH\n" and stream.read_text() == "OWNER STREAM\n"
    text = (views.folder()/"console-mind.md").read_text()
    assert graph.as_uri() in text and stream.as_uri() in text and "not written yet" not in text
    written = {p.relative_to(views.folder()).parts[0] for p in views.folder().rglob("*") if p.is_file()}
    assert written - {"mind.md", "thoughts.md"} <= {"console-config.md", "console-system.md", "console-mind.md", "console-plans"}
