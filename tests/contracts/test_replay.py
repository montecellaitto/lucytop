"""Doc 51's simulated day, through the real mind loop, librarian and stores: everything it put on the log keeps the contracts."""
import time

import pytest

import lucytop.knowledge.replay as harness
from talk import kept, of
from tests.knowledge.replay.conftest import embedder

pytestmark = pytest.mark.real_tools("git")


def test_the_simulated_day_keeps_the_contracts(tmp_path, settings, monkeypatch):
    settings(**{"stacks.folder": str(tmp_path/"stacks")})
    data, clock = harness.load(), harness.Clock(time.time())
    monkeypatch.setattr(time, "time", clock)
    replay = harness.Replay(data, clock, embedder())
    try:
        replay.seed()
        for m in data["moments"]:
            replay.moment(m)
    finally:
        replay.close()
    rows = kept()
    assert len(of(rows, "say")) > 10 and len(of(rows, "utterance")) > 10 and of(rows, "idea.strong")
