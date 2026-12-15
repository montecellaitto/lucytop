"""Doc 51's replay harness (51 §6 "how we'll know"; 51c the simulated day): the score never fails the suite. The test
asserts only that the day replays and scores; it writes <tmp>/replay-score.json and prints the score (LUCYTOP_REPLAY=1
prints it whole to the terminal; LUCYTOP_REPLAY_OUT=<file> keeps a copy of the JSON)."""
import json
import os
import time

import pytest

from tests.knowledge.conftest import FakeEmbedder
from tests.knowledge.replay import harness

pytestmark = [pytest.mark.real_tools("git"), pytest.mark.replay]


def test_replay_day_scores(tmp_path, settings, monkeypatch, capsys):
    settings(**{"stacks.folder": str(tmp_path/"stacks")})
    data = harness.load()
    clock = harness.Clock(time.time())
    monkeypatch.setattr(time, "time", clock)
    replay = harness.Replay(data, clock, FakeEmbedder())
    try:
        replay.seed()
        for m in data["moments"]:
            replay.moment(m)
        report = replay.report()
    finally:
        replay.close()
    (tmp_path/"replay-score.json").write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    if os.environ.get("LUCYTOP_REPLAY_OUT"):
        with open(os.environ["LUCYTOP_REPLAY_OUT"], "w", encoding="utf-8") as f:
            json.dump(report, f, indent=1, ensure_ascii=False)
    shown = harness.text(report)
    print(shown)
    if os.environ.get("LUCYTOP_REPLAY"):
        with capsys.disabled():
            print("\n"+shown)
    assert len(report["moments"]) == 17 and report["items"] > 0   # it ran; the score itself is reported, never asserted
