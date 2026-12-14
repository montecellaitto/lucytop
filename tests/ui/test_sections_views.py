"""Seam 5 I-3 (design 28 §2.3): every live view plane/views.py writes has a reader: a section row whose document the
leaf pane follows. Plans → console-plans/<plan>.md, Settings and Activity's Config row → console-config.md, Running's
System row → console-system.md, Knowledge's Mind row → console-mind.md."""
import pytest

import lucytop.core.config as lucy_config
import lucytop.plane.handoff as handoff
import lucytop.plane.views as views
from lucytop.ui.sections import activity, knowledge, plans, running, settings
from tests.ui.test_sections_a import loaded

PLAN = "# Tidy the logs\n\n- [ ] read the Logs pane\n- [x] ask the owner\n"


@pytest.fixture(autouse=True)
def fresh():
    lucy_config.reset()
    yield
    lucy_config.reset()


def test_every_live_view_has_a_row_that_opens_it():
    handoff.save("tidy", PLAN)
    written = set(views.write_all())
    p = plans.Plans()
    row = next(k for k in p.rows(loaded(p)) if k.endswith("tidy.md"))
    assert p.doc(row) == views.doc("plans", "tidy") and p.act("open", row).result() == views.doc("plans", "tidy")
    assert "```mermaid" in views.doc("plans", "tidy").read_text()
    s = settings.Settings()
    key = s.rows(loaded(s))[0]
    assert s.doc(key) == views.doc("config")                       # the leaf follows config in motion
    assert s.act("open", key).result() != views.doc("config")      # Enter shows the setting's file, never over it
    a = activity.Activity()
    assert a.rows(loaded(a))[0] == "config" and a.act("open", "config").result() == views.doc("config")
    r = running.Running()
    assert r.doc("system") == views.doc("system") and r.act("open", "system").result() == views.doc("system")
    k = knowledge.Knowledge()
    assert k.doc("mind") == views.doc("mind")
    readers = {views.doc("config"), views.doc("system"), views.doc("mind"), views.doc("plans", "tidy")}
    assert written == readers                                      # nothing written without a reader
