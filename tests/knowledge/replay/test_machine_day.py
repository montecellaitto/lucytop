"""Doc 51's machine-only test day (51 §6 "It gets smarter on its own"; machine_day.yaml, machine.py): the score never
fails the suite. The test asserts only that the day ran; it writes <tmp>/machine-score.json and prints the score
(LUCYTOP_REPLAY=1 prints it to the terminal; LUCYTOP_MACHINE_OUT=<file> keeps a copy of the JSON)."""
import json
import os
import time
from pathlib import Path

import pytest

from tests.knowledge.replay.conftest import embedder
import lucytop.knowledge.replay_machine as machine

pytestmark = [pytest.mark.real_tools("git"), pytest.mark.replay]


@pytest.mark.slow   # the five-day run (minutes): the full gate only (LUCYTOP_FULL_TESTS=1)
def test_machine_day_scores(tmp_path, settings, monkeypatch, capsys):
    settings(**{"stacks.folder": str(tmp_path/"stacks")})
    data = machine.load()
    clock = machine.harness.Clock(time.time())
    monkeypatch.setattr(time, "time", clock)
    import lucytop.ui.services as lucy_services
    monkeypatch.setattr(lucy_services, "_run", machine.launchctl)   # the day's machine's launchd, never the real one
    day = machine.MachineDay(data, clock, embedder())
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


def form(label):
    """A label's form in tests/knowledge/replay/real_shapes.yaml: a repeat (#N) dropped, digits as N, a volume's name
    as the capture masked it."""
    import re
    label = re.sub(r"(?<!System)/Volumes/[^ ·]+", "/Volumes/External", re.sub(r"#\d+$", "", str(label)))
    return re.sub(r"-?\d+", "N", label)


def test_machine_day_labels_are_real():
    """Every row label the day writes (streams and episodes) has a counterpart in the captured real shapes of its
    job(s), so the day never again tests labels no collector job writes."""
    shapes = machine.harness.load(Path(__file__).with_name("real_shapes.yaml"))["jobs"]
    real = lambda jobs: {form(r[0]) for job in jobs for r in (shapes.get(job) or {}).get("rows") or ()}
    data = machine.load()
    written = [([s["job"]], r[0]) for s in data["streams"] for r in s.get("rows") or ()]
    written += [([s["job"]], "Program 1") for s in data["streams"] if s.get("programs")]
    for e in data["episodes"]:
        jobs = e["job"] if isinstance(e.get("job"), list) else [e.get("job")]
        for key in ("add", "drop"):
            got = e.get(key) or ()
            for job, items in (got.items() if isinstance(got, dict) else [(None, got)]):
                written += [([job] if job else jobs, item[0] if key == "add" else item) for item in items]
    assert not sorted({(str(jobs), label) for jobs, label in written if form(label) not in real(jobs)})
