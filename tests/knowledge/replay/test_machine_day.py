"""Doc 51's machine-only test day (51 §6 "It gets smarter on its own"; machine_day.yaml, machine.py): the score never
fails the suite. The test asserts only that the day ran; it writes <tmp>/machine-score.json and prints the score
(LUCYTOP_REPLAY=1 prints it to the terminal; LUCYTOP_MACHINE_OUT=<file> keeps a copy of the JSON)."""
import json
import os
import time

import pytest

from tests.knowledge.conftest import FakeEmbedder
from tests.knowledge.replay import machine

pytestmark = [pytest.mark.real_tools("git"), pytest.mark.replay]


def test_machine_day_scores(tmp_path, settings, monkeypatch, capsys):
    settings(**{"stacks.folder": str(tmp_path/"stacks")})
    data = machine.load()
    clock = machine.harness.Clock(time.time())
    monkeypatch.setattr(time, "time", clock)
    day = machine.MachineDay(data, clock, FakeEmbedder())
    try:
        day.run()
        report = day.score()
    finally:
        day.close()
    (tmp_path/"machine-score.json").write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    if os.environ.get("LUCYTOP_MACHINE_OUT"):
        with open(os.environ["LUCYTOP_MACHINE_OUT"], "w", encoding="utf-8") as f:
            json.dump(report, f, indent=1, ensure_ascii=False)
    shown = machine.text(report)
    print(shown)
    if os.environ.get("LUCYTOP_REPLAY"):
        with capsys.disabled():
            print("\n"+shown)
    assert report["surprises"] > 0 and len(report["episodes"]) == len(data["episodes"])   # it ran; the score is reported, never asserted
