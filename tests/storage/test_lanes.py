"""Every topic LucyTop publishes has its lane in config/data/message_kinds.yaml."""
import ast
import fnmatch
from pathlib import Path

import yaml

import lucytop.core.config as lucy_config
import lucytop.storage.log as lucy_log
import lucytop.storage.message as lucy_message

SRC = Path(lucy_config.ROOT)/"src"/"lucytop"
COMPUTED = ("stream.librarian", "draft.created", "draft.applied", "draft.rejected", "settings.changed", "summary.spec", "stack.read", "stack.search",
            "stack.revert", "selfmod.explained", "llm.offline", "chat.ended", "chat.agreed", "chat.closed",
            "deliver", "response", "observe", "recall.query", "recall.decided", "tool.call", "tool.result")   # through a variable


def topics():
    """(topic, where) of each publish call's topic written in the code; an f-string's holes as x."""
    for file in sorted(SRC.rglob("*.py")):
        for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call) or getattr(node.func, "attr", getattr(node.func, "id", "")) not in ("publish", "_publish", "emit", "_emit"):
                continue
            for arg in node.args[:3]:
                for one in ast.walk(arg) if isinstance(arg, ast.IfExp) else (arg,):
                    text = one.value if isinstance(one, ast.Constant) and isinstance(one.value, str) else \
                        "".join(v.value if isinstance(v, ast.Constant) else "x" for v in one.values) if isinstance(one, ast.JoinedStr) else ""
                    if "." in text and " " not in text and not text.startswith(("x.", "lucytop.")):   # lucytop.: NATS subjects
                        yield text, f"{file.name}:{node.lineno}"


def test_every_topic_has_a_lane():
    found = list(topics())
    assert len(found) > 30
    assert [(t, at) for t, at in [*found, *((t, "") for t in COMPUTED)] if lucy_log.lane(t) is None] == []


def test_every_narrated_topic_has_a_lane():
    """config/data/narratives.yaml says how each event reads, so it names them all."""
    text = yaml.safe_load((Path(lucy_config.ROOT)/"config"/"data"/"narratives.yaml").read_text(encoding="utf-8"))
    names = [k for part in text.values() if isinstance(part, dict) for k in part if str(k).startswith("bus.") and k.count(".") >= 1]
    assert len(names) > 30
    assert [n for n in names if lucy_log.lane(n[4:]) is None and lucy_log.lane(n[4:]+".x") is None] == []


def test_which_lane_wins():
    for topic, lane in (("knowledge.erased", "durable"), ("knowledge.progress", "live"), ("state.changed.power", "live"),
                        ("stream.owner", "durable"), ("logs.batch", "live"), ("never.heard.of", None)):
        assert lucy_log.lane(topic) == lane
    assert lucy_log.durable("never.heard.of")   # a topic somebody forgot is kept, not lost


def test_the_list_old_windows_read_says_the_same():
    """config/data/bus_lanes.yaml, kept one milestone for code from before the registry."""
    lanes = lucy_config.base("config/data/bus_lanes.yaml")
    live = lambda t: t not in lanes["durable"] and any(fnmatch.fnmatchcase(t, p) for p in lanes["live"])
    for kind in lucy_message.kinds().values():
        for topic in kind.topics[1:] or kind.topics:
            assert ("live" if live(topic.replace("*", "x")) else "durable") == kind.lane, topic


def test_a_setting_cannot_take_a_topic_off_the_log(monkeypatch):
    monkeypatch.setattr(lucy_config, "overrides", lambda: {"data/message_kinds.yaml": {"say": {"lane": "live"}}})
    assert lucy_log.lane("stream.owner") == "durable"
