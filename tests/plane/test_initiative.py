"""Initiative core (plan 42 T7): owner-only levels, budgets clamped by code caps, event nudges."""
import fnmatch
import json

import pytest
import yaml

import lucytop.core.config as lucy_config
import lucytop.knowledge.selfmod as lucy_selfmod
import lucytop.plane.initiative as initiative
import lucytop.plane.journal as lucy_journal
import lucytop.plane.pause as lucy_pause
import lucytop.plane.store as store
from tests.plane.helpers import VoiceTmux


@pytest.fixture
def cfg(monkeypatch):
    """Override config values by dotted path for one test."""
    over, real = {}, lucy_config.get

    def get(path, *default):
        return over[path] if path in over else real(path, *default)
    monkeypatch.setattr(lucy_config, "get", get)
    return over


@pytest.mark.parametrize("by,ok", [("lucy", False), ("luke", False), ("task", False), ("selfmod", False),
                                   ("lucy-prompt", False), ("owner", True), ("cli", True), ("control", True)])
def test_level_set_only_by_owner_doors(monkeypatch, by, ok):
    import lucytop.lucy.drafts as lucy_drafts
    import lucytop.lucy.settings as lucy_settings
    key = "lucytop.yaml:initiative.levels.lucy"
    if by in ("lucy", "luke"):   # a voice's server: no setting, no setting or file draft reaches an owner-only key
        monkeypatch.setenv("LUCY_PANE", {"lucy": "C", "luke": "CC"}[by])
        text = yaml.safe_load(lucy_settings.target_text("file", "lucytop.yaml"))
        text["stacks"]["autonomous"] = False
        for attempt in (lambda: lucy_settings.set_value(key, 3), lambda: lucy_drafts.create("setting", key, "3", "w"),
                        lambda: lucy_drafts.create("file", "lucytop.yaml", yaml.safe_dump(text), "w")):
            with pytest.raises(ValueError, match="owner-only"):
                attempt()
        assert lucy_config.get("initiative.levels.lucy") == 2 and lucy_config.get("stacks.autonomous") is True
    if by == "control":   # the owner's own setting door still works
        lucy_settings.set_value(key, 1)
        assert initiative.level("lucy") == 1
    with store.connect() as db:
        if not ok:
            with pytest.raises(ValueError):
                initiative.set_level("lucy", 3, by=by, db=db)
            assert initiative.level("lucy", db) == 2 and initiative.level_changes(db) == []
            return
        was = initiative.level("lucy", db)
        initiative.set_level("lucy", 3, by=by, db=db)
        assert initiative.level("lucy", db) == 3 and initiative.level("luke", db) == 2
        (change,) = initiative.level_changes(db)   # the audit record T11 reads
        assert (change["voice"], change["level"], change["was"], change["by"], change["active"]) == ("lucy", 3, was, by, True)
        meta = json.loads(db.execute("SELECT value FROM meta WHERE key='initiative.level.lucy'").fetchone()[0])
        assert meta["version"] == change["version"] and meta["by"] == by
        assert db.execute("SELECT COUNT(*) FROM journal WHERE source='initiative' AND kind='setting'").fetchone()[0] == 1
        assert db.execute("SELECT COUNT(*) FROM events WHERE topic='initiative.level'").fetchone()[0] == 1


@pytest.mark.parametrize("name", ["initiative.levels.lucy", "initiative.budget.acts_per_hour", "initiative.quiet_seconds",
                                  "stacks.autonomous", "stacks.writes_per_hour"])
def test_initiative_outside_selfmod_scope(name):
    assert any(fnmatch.fnmatchcase(name, key) for key in lucy_selfmod.PROTECTED_KEYS), name
    with pytest.raises(AssertionError):
        lucy_selfmod.check_scope({"prompts": [], "tunables": {name: (0.1, 0.2)}})


SCHEMA = yaml.safe_load((lucy_config.ROOT/"config"/"schema.yaml").read_text(encoding="utf-8"))


@pytest.mark.parametrize("key,value,want", [
    ("nudges_per_hour", 4, 4), ("nudges_per_hour", 10**6, initiative.CAPS["nudges_per_hour"]),
    ("acts_per_hour", 10**6, initiative.CAPS["acts_per_hour"]), ("acts_per_hour", -5, 0), ("acts_per_hour", "x", 0),
    ("hook_bytes_per_day", 10**12, initiative.CAPS["hook_bytes_per_day"]), ("hook_bytes_per_day", True, 0),
    ("quiet_seconds", 1, initiative.QUIET_FLOOR), ("quiet_seconds", 600, 600), ("level", 99, initiative.MAX_LEVEL),
    ("level", "high", 0)])
def test_budgets_clamped_to_code_caps(cfg, key, value, want):
    for name, cap in initiative.CAPS.items():   # the code caps sit at or above what the schema lets config hold
        assert cap >= SCHEMA[f"lucytop.yaml:initiative.budget.{name}"]["max"]
    assert initiative.QUIET_FLOOR <= SCHEMA["lucytop.yaml:initiative.quiet_seconds"]["min"]
    if key == "quiet_seconds":
        cfg["initiative.quiet_seconds"] = value
        assert initiative.quiet_seconds() == want
        return
    if key == "level":
        cfg["initiative.levels.luke"] = value
        assert initiative.level("luke") == want
        return
    cfg[f"initiative.budget.{key}"] = value
    assert initiative.budget("lucy")[key] == {"used": 0, "limit": want}
    if want:   # use() never spends past the clamped limit
        assert initiative.use("lucy", key, want) and not initiative.use("lucy", key, 1)
        assert initiative.budget("lucy")[key]["used"] == want


def _lucy_idle(at=None):
    with store.connect() as db:
        lucy_journal.record_now(db, "lucy-claude", "request", "turn", key="C", at=at)
        lucy_journal.record_now(db, "lucy-claude", "reply", "turn", key="C", end=True, at=at)
        db.commit()


EVENT = {"id": 1, "topic": "mind.surprise", "source": "librarian",   # doc 51: a machine surprise worth raising wakes
         "payload": {"why": "apps changed 40 rows", "stream": "changes:apps", "wake": True}}


@pytest.mark.parametrize("case,want", [("idle", "typed"), ("level0", "quiet level"), ("paused", "paused"),
                                       ("over budget", "over budget"), ("busy", "busy"), ("recent prompt", "owner typing"),
                                       ("half typed", "owner typing"), ("turn just ended", "owner typing"),
                                       ("open mark", "busy"), ("pane error", "not open"), ("mark replaced", "not open"),
                                       ("not an event", "ignored"), ("own act", "ignored")])
def test_nudge_respects_pause_budget_busy_level0(cfg, case, want):
    import time
    now = time.time()
    _lucy_idle(at=now-1 if case == "recent prompt" else now-3600)
    tmux = VoiceTmux(screen="╭─\n│ > draft\n╰─") if case == "half typed" else VoiceTmux()
    if case in ("pane error", "mark replaced"):   # an unforeseen tmux failure (after another nudge's mark, for one)
        def broken(*args, timeout=None):
            if case == "mark replaced":
                initiative.begin_turn("lucy", "other", now=now+5)
            raise OSError("tmux gone")
        tmux = broken
        tmux.sends = lambda: []
    event = dict(EVENT)
    with store.connect() as db:
        if case == "level0":
            initiative.set_level("lucy", 0, by="cli", db=db)
        if case == "paused":
            lucy_pause.on(db, "cli")
        if case == "busy":
            lucy_journal.record_now(db, "lucy-claude", "request", "turn", key="C", at=now-3600)
        if case == "turn just ended":   # the prompt long ago, the turn's end just now: quiet counts from the end
            lucy_journal.record_now(db, "lucy-claude", "request", "turn", key="C", at=now-3600)
            lucy_journal.record_now(db, "lucy-claude", "reply", "turn", key="C", end=True, at=now-1)
        if case == "open mark":
            initiative.begin_turn("lucy", "earlier", db, now=now-10)
        db.commit()
    if case == "over budget":
        cfg["initiative.budget.nudges_per_hour"] = 0
    if case == "not an event":   # a fixed topic of the old list: no longer a wake (doc 51: surprise is the source)
        event["topic"] = "task.finished"
    if case == "own act":
        event["source"] = "lucy"
    got = initiative.Nudger("lucy", tmux=tmux).nudge(event)
    assert got == want
    sent = [a for a in tmux.sends() if a[-1] != "Enter"]
    with store.connect() as db:
        nudges = db.execute("SELECT COUNT(*) FROM events WHERE topic='initiative.nudge'").fetchone()[0]
        assert initiative.budget("lucy", db)["nudges_per_hour"]["used"] == (1 if want == "typed" else 0)
        assert initiative.in_turn("lucy", db) == (case in ("idle", "open mark", "mark replaced"))
    if want == "typed":
        assert nudges == 1 and len(sent) == 1 and sent[0][-1].startswith("[initiative]") and "\n" not in sent[0][-1]
    else:
        assert nudges == 0 and sent == []


def test_nudge_largest_surprise_first_in_words(cfg):
    """DP pack3: of several machine surprises due, the largest comes first; its nudge says it in words, never JSON."""
    nudger = initiative.Nudger("lucy")
    due = [{"id": i, "topic": "mind.surprise", "source": "librarian",
            "payload": {"wake": True, "felt": felt, "why": f"the Data volume went to {pct}% used"}}
           for i, (felt, pct) in enumerate(((2.0, 90), (5.0, 92), (3.0, 91)))]
    first = nudger.first(due)
    line = initiative.nudge_line("lucy", 2, first)
    assert first["id"] == 1 and "the Data volume went to 92% used" in line and "{" not in line
    import threading   # the live run: what came while a nudge was handled is one choice, the largest surprise nudged
    stop, called, all_in, nudged = threading.Event(), threading.Event(), threading.Event(), []

    def subscribe(topics, stop):
        yield dict(due[0], id=9)
        called.wait(5)
        yield from due
        all_in.set()
        stop.wait(5)

    def nudge(event):
        nudged.append(event["id"])
        called.set()
        all_in.wait(5)
        if len(nudged) == 2:
            stop.set()
    live = initiative.Nudger("lucy", subscribe=subscribe)
    live.nudge = nudge
    live.run(stop)
    assert nudged == [9, 1]
