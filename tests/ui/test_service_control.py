"""B16 service control (owner: "yes it should start and stop system services"): the fixed launchctl lines, the live
re-check, the never-touch list, a system daemon's sudo line handed to Lazy as a command, the ⚠ before every act and
voices that only propose. launchctl is the sandbox's kind of fake (a recording script, conftest.fake_tool style) under
another file name, so the in-process guard against real login-service changes stays on."""
import os
import subprocess
from pathlib import Path

import pytest

import lucytop.core.config as lucy_config
import lucytop.core.keys as keys
import lucytop.llm.tools as lucy_tools
import lucytop.lucy.mcp as lucy_mcp
import lucytop.lucy.panes as lucy_panes
import lucytop.plane.actions as actions
import lucytop.plane.store as lucy_store
import lucytop.ui.services as services
from tests.conftest import fake_tool

UID = os.getuid()
GUI = f"gui/{UID}"
LABEL = "io.test.svc"

FAKE = r'''#!/bin/sh
# a stateful fake launchctl: one state file per domain/label (running | loaded | absent) under $STATE
printf '%s\n' "launchctl $*" >> "$LOG"
target() { printf '%s' "$1" | tr '/' '_'; }
case "$1" in
  print)
    f="$STATE/$(target "$2")"; s=absent; [ -f "$f" ] && s=$(cat "$f")
    case "$s" in
      running) printf '%s = {\n\tstate = running\n\tpid = 4242\n}\n' "$2"; exit 0;;
      loaded) printf '%s = {\n\tstate = not running\n}\n' "$2"; exit 0;;
      broken) echo "launchctl: internal error" >&2; exit 5;;
      *) echo "Could not find service \"x\" in domain" >&2; exit 113;;
    esac;;
  kickstart) printf running > "$STATE/$(target "$3")";;
  bootout) printf absent > "$STATE/$(target "$2")";;
  bootstrap) label=$(basename "$3" .plist); printf running > "$STATE/$(target "$2/$label")";;
  list) for f in "$STATE"/*; do [ -f "$f" ] || continue; printf -- '-\t0\t%s\n' "$(basename "$f" | sed 's/^[^_]*_[^_]*_//')"; done;;
esac
exit 0
'''


@pytest.fixture(autouse=True)
def fresh():
    lucy_config.reset()
    yield
    lucy_config.reset()


@pytest.fixture
def fake(tmp_path, monkeypatch):
    """The fake launchctl as services._run's launchctl: set(label, state, domain) seeds it, calls() reads its log."""
    folder = tmp_path/"fakebin"
    fake_tool(folder, "fake-launchctl", 0, log=tmp_path/"unused.log")   # the sandbox's recording fake, then made stateful
    script = folder/"fake-launchctl"
    script.write_text(FAKE)
    state, log = tmp_path/"state", tmp_path/"launchctl.log"
    state.mkdir()
    monkeypatch.setenv("STATE", str(state))
    monkeypatch.setenv("LOG", str(log))

    def run(argv):
        assert argv[0] == "launchctl", argv   # every line LucyTop runs starts with the bare launchctl (PATH, like service.py)
        return subprocess.run([str(script), *argv[1:]], capture_output=True, text=True, timeout=10)
    monkeypatch.setattr(services, "_run", run)

    class Fake:
        def set(self, label, value, domain=GUI):
            (state/f"{domain}/{label}".replace("/", "_")).write_text(value)

        def calls(self):
            return log.read_text().splitlines() if log.exists() else []

        def changes(self):
            return [c for c in self.calls() if c.split()[1] not in ("print", "list")]   # the read-only calls left out
    return Fake()


@pytest.fixture
def agent(monkeypatch, tmp_path):
    """A plist for LABEL in ~/Library/LaunchAgents (the test's HOME)."""
    folder = Path(os.path.expanduser("~"))/"Library"/"LaunchAgents"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder/f"{LABEL}.plist"
    import plistlib
    path.write_bytes(plistlib.dumps({"Label": LABEL, "ProgramArguments": ["/bin/sleep", "600"]}))
    path.chmod(0o644)
    return path


# ---- the fixed lines ------------------------------------------------------------------------------------------------

def test_each_action_argv_is_fixed():
    assert services.launchctl_argv("restart", GUI, LABEL) == ["launchctl", "kickstart", "-k", f"{GUI}/{LABEL}"]
    assert services.launchctl_argv("stop", GUI, LABEL) == ["launchctl", "bootout", f"{GUI}/{LABEL}"]
    assert services.launchctl_argv("start", GUI, LABEL, "/p/x.plist") == ["launchctl", "bootstrap", GUI, "/p/x.plist"]
    assert services.sudo_command("stop", "com.example.d") == "sudo launchctl bootout system/com.example.d"
    assert services.sudo_command("start", "com.example.d", "/Library/LaunchDaemons/a b.plist") == \
        "sudo launchctl bootstrap system '/Library/LaunchDaemons/a b.plist'"
    for bad in ("x;rm -rf /", "../x", "", "a b", "-x"):
        with pytest.raises(ValueError):
            services.launchctl_argv("stop", GUI, bad)
    with pytest.raises(ValueError):
        services.launchctl_argv("stop", "gui/0" if UID else "gui/1", LABEL)   # another user's domain
    with pytest.raises(ValueError):
        services.launchctl_argv("start", GUI, LABEL)   # start needs the plist


def test_restart_stop_start_run_their_lines(fake, agent):
    fake.set(LABEL, "running")
    got = services.act(LABEL, GUI, "restart", "running", "control")
    assert got.ok and got.state == "running", got
    assert fake.changes() == [f"launchctl kickstart -k {GUI}/{LABEL}"]
    got = services.act(LABEL, GUI, "stop", "running", "control")
    assert got.ok and got.state == "absent", got
    got = services.act(LABEL, GUI, "start", "absent", "control")
    assert got.ok and got.state == "running", got
    assert fake.changes()[1:] == [f"launchctl bootout {GUI}/{LABEL}", f"launchctl bootstrap {GUI} {agent}"]
    # every act re-checked first: a print right before each change
    calls = fake.calls()
    for i, c in enumerate(calls):
        if c.split()[1] != "print":
            assert calls[i-1] == f"launchctl print {GUI}/{LABEL}", calls


def test_restart_of_a_loaded_agent_and_the_journal_and_event(fake, agent):
    fake.set(LABEL, "loaded")
    assert services.act(LABEL, GUI, "restart", "loaded", "control").ok
    import lucytop.plane.journal as lucy_journal
    lucy_journal.flush(5)
    with lucy_store.connect() as db:
        events = db.execute("SELECT topic, source, payload FROM events WHERE topic='service.action'").fetchall()
        rows = db.execute("SELECT source, text FROM journal WHERE text LIKE 'service restart%'").fetchall()
    assert events and events[-1]["source"] == "control" and LABEL in events[-1]["payload"]
    assert rows and rows[-1]["source"] == "control"


# ---- the live re-check --------------------------------------------------------------------------------------------

def test_recheck_refuses_a_changed_service(fake, agent):
    fake.set(LABEL, "loaded")   # the view showed it running
    got = services.act(LABEL, GUI, "restart", "running", "control")
    assert not got.ok and got.changed and got.state == "loaded"
    assert got.text.startswith("Changed since last reading — refreshed")
    fake.set(LABEL, "absent")
    got = services.act(LABEL, GUI, "stop", "loaded", "control")
    assert got.changed and got.state == "absent"
    fake.set(LABEL, "running")
    assert services.act(LABEL, GUI, "start", "absent", "control").changed
    assert fake.changes() == []   # nothing ran


def test_recheck_unknown_state_never_acts(fake, agent):
    fake.set(LABEL, "broken")
    got = services.act(LABEL, GUI, "restart", "running", "control")
    assert not got.ok and not got.changed and "could not re-check" in got.text
    assert fake.changes() == []


def test_a_state_the_action_cannot_act_on_is_refused():
    assert "cannot start" in services.refusal(LABEL, GUI, "start", "running")
    assert "cannot stop" in services.refusal(LABEL, GUI, "stop", "absent")
    assert services.refusal(LABEL, GUI, "restart", "loaded") is None


def test_start_needs_your_own_plist(fake, agent):
    fake.set(LABEL, "absent")
    agent.chmod(0o666)
    assert "not owned by you alone" in services.act(LABEL, GUI, "start", "absent").text
    agent.chmod(0o644)
    import plistlib
    agent.write_bytes(plistlib.dumps({"Label": "io.other"}))
    assert "does not name the label" in services.act(LABEL, GUI, "start", "absent").text
    agent.unlink()
    target = agent.parent/"elsewhere.plist"
    target.write_bytes(plistlib.dumps({"Label": LABEL}))
    agent.symlink_to(target)
    assert "not a regular file" in services.act(LABEL, GUI, "start", "absent").text
    agent.unlink()
    assert "no plist" in services.act(LABEL, GUI, "start", "absent").text
    assert fake.changes() == []


# ---- the never-touch list -----------------------------------------------------------------------------------------

def test_never_touch_list(fake, settings):
    for label in ("com.apple.WindowServer", "com.apple.loginwindow", "com.apple.securityd", "com.apple.opendirectoryd",
                  "com.apple.coreservicesd", "com.apple.metadata.mds", "com.apple.metadata.mds.scan", "com.apple.launchd",
                  "COM.APPLE.WINDOWSERVER", "io.lucytop.collector", str(lucy_config.get("collector.label"))):
        assert services.untouchable(label), label
        for domain in (GUI, "system"):
            assert "never-touch" in services.refusal(label, domain, "restart"), (label, domain)
            got = services.act(label, domain, "restart", "running", "control")
            assert not got.ok and "never-touch" in got.text
    # prefixes match only at a label boundary
    for label in ("com.apple.WindowServerX", "com.apple.mdsync", "com.apple.metadata.mdsx", "io.lucytop.e2e.svc.1"):
        assert services.untouchable(label) is None, label
    assert fake.calls() == []   # refused before any launchctl call, even a print
    # config only adds
    settings(**{"services.never_touch_extra": ["com.example.precious"]})
    assert services.untouchable("com.example.precious.helper")
    assert services.untouchable("com.apple.WindowServer")
    assert set(services.NEVER_TOUCH) <= set(services.never_touch())


def test_the_running_collector_label_is_never_touched(monkeypatch):
    monkeypatch.setenv("LUCYTOP_COLLECTOR_LABEL", "io.example.mine")
    assert services.untouchable("io.example.mine")[1].startswith("LucyTop's own collector")


# ---- system daemons: a sudo command handed to Lazy ------------------------------------------------------------------

def test_system_daemon_becomes_a_command_for_lazy(fake, monkeypatch):
    typed = []
    monkeypatch.setattr(lucy_mcp, "lazy_put", lambda text: typed.append(text) or "OK: at Lazy's prompt")
    fake.set("com.example.d", "running", "system")
    got = services.act("com.example.d", "system", "restart", "running", "control")
    assert got.ok, got
    assert typed == ["sudo launchctl kickstart -k system/com.example.d"]
    assert fake.changes() == []   # LucyTop never ran it (never sudo)
    with lucy_store.connect() as db:
        (a,) = actions.listing(db, states=None, kinds="command")
    assert a.state == "done" and a.payload["service"]["label"] == "com.example.d"
    assert a.payload["command"] == typed[0]
    # changed since the reading: nothing typed
    fake.set("com.example.d", "absent", "system")
    assert services.act("com.example.d", "system", "stop", "running", "control").changed
    assert len(typed) == 1


def test_system_start_needs_the_daemon_plist(fake, monkeypatch):
    monkeypatch.setattr(lucy_mcp, "lazy_put", lambda text: pytest.fail("typed"))
    got = services.act("com.example.nothere", "system", "start", "absent", "control")
    assert not got.ok and "no plist" in got.text


# ---- the ⚠ before every act ---------------------------------------------------------------------------------------

def test_view_keys_are_destructive_and_never_a_voice_key():
    verbs = set(services.SERVICE_VERBS)
    assert verbs <= keys.DESTRUCTIVE and verbs <= keys.VOICE_REFUSED
    bound = {k: keys.lookup("common", k) for k in ("O", "X", "K")}
    assert bound == {"O": "start_service", "X": "stop_service", "K": "restart_service"}
    assert {"O", "X", "K"} <= keys.voice_refused_keys()
    assert keys.check() == []
    for k in ("O", "X", "K"):
        assert isinstance(keys.dispatch("common", k, lambda v: pytest.fail("acted"), confirm_text="⚠ ?"), keys.Confirm)


class Marks(list):
    def __call__(self, *args):
        self.append(args)
        return ""


def panel(fake, **kw):
    marks = Marks()
    p = services.Panel(by="dashboard", pane="%9", tmux=marks, **kw)
    return p, marks


ROWS = (("User 4242", LABEL), ("System · com.apple.WindowServer", "PID 77"), ("System · com.example.d", "inactive"))


def test_panel_asks_before_it_acts(fake, agent):
    fake.set(LABEL, "running")
    p, marks = panel(fake)
    try:
        assert p.move(ROWS, 1).label == LABEL
        assert p.key("K", ROWS) and p.confirm is not None
        text = p.confirm.text
        assert "⚠ Restart" in text and LABEL in text and GUI in text and "kickstart -k" in text
        assert p.footer().startswith("⚠ y/n? ")
        assert fake.changes() == [] and p.pending is None   # nothing ran before the answer
        p.marks.shutdown(wait=True)
        assert ("set-option", "-p", "-t", "%9", "@lucy_confirm", text) in marks
        p.marks = services.ThreadPoolExecutor(max_workers=1)
        assert p.key("n", ROWS) and p.confirm is None and p.message == "cancelled"
        assert fake.changes() == []
        p.key("K", ROWS)
        assert p.key("y", ROWS) and p.pending is not None
        p.pending[0].result(timeout=10)
        p.tick()
        assert fake.changes() == [f"launchctl kickstart -k {GUI}/{LABEL}"]
        assert "restart done" in p.message
        p.marks.shutdown(wait=True)
        assert ("set-option", "-pu", "-t", "%9", "@lucy_confirm") in marks   # the mark cleared once answered
    finally:
        p.close()


def test_panel_refuses_the_never_touch_list_before_the_question(fake):
    p, _ = panel(fake)
    try:
        p.sel = ("com.apple.WindowServer", "system")
        assert p.key("X", ROWS) and p.confirm is None and "never-touch" in p.message
        p.sel = ("com.example.d", "system")
        assert p.key("O", ROWS) and p.confirm is None and "cannot start" in p.message   # loaded: restart, not start
        p.key("K", ROWS)
        assert p.confirm is not None and "sudo launchctl kickstart -k system/com.example.d" in p.confirm.text
    finally:
        p.close()


def test_panel_rows_show_the_state_an_act_found(fake, agent):
    t = [100.0]
    p, _ = panel(fake, clock=lambda: t[0])
    try:
        p.absent = {"io.test.off": "/x/io.test.off.plist"}
        view = p.view_rows(ROWS)
        assert ("User absent", "io.test.off") in view and ("User 4242", LABEL) in view
        p.after[(LABEL, GUI)] = ("absent", None, t[0])
        view = p.view_rows(ROWS)
        assert ("User absent", LABEL) in view and ("User 4242", LABEL) not in view
        assert [e.state for e in p.entries(ROWS) if e.label == LABEL] == ["absent"]
        t[0] += float(lucy_config.get("services.overlay_seconds"))+1
        assert ("User 4242", LABEL) in p.view_rows(ROWS)   # the stored reading wins again
        lines = services.display(p.view_rows(ROWS), (), (), 120, ("User", LABEL))
        assert any("▶ "+LABEL in str(t) for _, t in lines)
        assert any("NOT LOADED" in k for k, _ in lines)
    finally:
        p.close()


def test_control_running_rows_ask_first_and_refuse_never_touch(fake, agent, monkeypatch):
    import lucytop.ui.console as console
    import lucytop.ui.sections.running as running
    sec = running.Running()
    monkeypatch.setattr(sec, "read", lambda: sec.data)   # the console's loads keep the rows set below (no store, no launchctl)
    e = services.Entry(LABEL, GUI, "running", 4242, "User", str(agent))
    never = services.Entry("com.apple.WindowServer", "system", "running", 77, "System")
    sec.data = {"extra": {"services": [e, never]}}
    assert sec.needs_confirm("restart_service", f"svc|{GUI}|{LABEL}")
    q = sec.question("restart_service", f"svc|{GUI}|{LABEL}")
    assert "⚠ Restart" in q and LABEL in q and GUI in q
    assert "never-touch" in sec.refusal("stop_service", "svc|system|com.apple.WindowServer")
    assert sec.refusal("stop_service", "collector")   # not a service row
    c = console.Console(sections=[sec], tmux=Marks(), pane="%9")
    try:
        c.current, c.rowkeys[1], c.sel[1] = 1, ["svc|system|com.apple.WindowServer", f"svc|{GUI}|{LABEL}"], "svc|system|com.apple.WindowServer"
        c.key("X")
        assert c.confirm is None and "never-touch" in c.message[0]   # refused before any ⚠
        c.sel[1] = f"svc|{GUI}|{LABEL}"
        fake.set(LABEL, "running")
        c.key("K")
        assert c.confirm is not None and LABEL in c.confirm.text and fake.changes() == []
        c.key("y")
        for _ in range(200):
            c.tick()
            if fake.changes():
                break
            import time
            time.sleep(0.02)
        assert fake.changes() == [f"launchctl kickstart -k {GUI}/{LABEL}"]
    finally:
        c.close()


# ---- voices only propose ------------------------------------------------------------------------------------------

def test_voice_tool_is_heavy_and_never_preallowed():
    t = lucy_tools.CATALOG["service_control"]
    assert t.grade == "heavy" and t.roles == frozenset({"lucy", "luke"})
    assert "mcp__lucytop__service_control" not in lucy_panes.ALLOWED
    assert "mcp__lucytop__service_control" not in lucy_panes.LUKE_ALLOWED
    assert lucy_panes.ALLOWED == lucy_tools.allowed("lucy")
    assert "service" in actions.LUCY_REFUSED and "service" in actions.KINDS


def test_voice_only_proposes_then_the_owner_decides(fake, agent):
    fake.set(LABEL, "running")
    out = lucy_mcp.service_control(LABEL, GUI, "restart")
    assert out.startswith("OK: decision #"), out
    assert fake.changes() == []   # nothing ran
    with lucy_store.connect() as db:
        (a,) = actions.listing(db, kinds="service")
        assert a.state == "proposed" and a.payload == {"label": LABEL, "domain": GUI, "action": "restart", "expected": "running"}
        with pytest.raises(ValueError, match="in Lucy Control"):
            actions.decide(db, a.id, "approve", "lucy-prompt")   # Lucy's approve never runs it
        assert fake.changes() == []
        out = actions.decide(db, a.id, "approve", "control")
        assert "restart done" in out and actions.get(db, a.id).state == "done"
    assert fake.changes() == [f"launchctl kickstart -k {GUI}/{LABEL}"]


def test_voice_proposal_goes_stale_when_the_service_changed(fake, agent):
    fake.set(LABEL, "running")
    assert lucy_mcp.service_control(LABEL, GUI, "stop").startswith("OK")
    fake.set(LABEL, "absent")
    with lucy_store.connect() as db:
        (a,) = actions.listing(db, kinds="service")
        with pytest.raises(ValueError, match="Changed since last reading"):
            actions.decide(db, a.id, "approve", "control")
        assert actions.get(db, a.id).state == "stale"
    assert fake.changes() == []


def test_voice_never_touch_and_system_proposals(fake, monkeypatch):
    assert "never-touch" in lucy_mcp.service_control("com.apple.WindowServer", "system", "restart")
    assert "never-touch" in lucy_mcp.service_control("io.lucytop.collector", GUI, "restart")
    with lucy_store.connect() as db:
        assert actions.listing(db, states=None) == []
    typed = []
    monkeypatch.setattr(lucy_mcp, "lazy_put", lambda text: typed.append(text) or "OK")
    fake.set("com.example.d", "running", "system")
    assert lucy_mcp.service_control("com.example.d", "system", "stop").startswith("OK")
    with lucy_store.connect() as db:
        (a,) = actions.listing(db, kinds="command")
        assert a.payload["command"] == "sudo launchctl bootout system/com.example.d" and a.risk == "deletes"
        with pytest.raises(ValueError, match="in Lucy Control"):
            actions.decide(db, a.id, "approve", "lucy-prompt")
        actions.decide(db, a.id, "approve", "control")
    assert typed == ["sudo launchctl bootout system/com.example.d"] and fake.changes() == []


def test_dashboard_key_refuses_the_service_keys(monkeypatch):
    monkeypatch.setattr(lucy_mcp, "_viewer", lambda key: "%1")
    monkeypatch.setattr(lucy_mcp, "_views", lambda: ["%1"])
    monkeypatch.setattr(lucy_mcp, "_marked", lambda pane: "")
    monkeypatch.setattr(lucy_mcp, "_input_state", lambda pane: "")
    monkeypatch.setattr(lucy_mcp, "tmux", lambda *a: pytest.fail(f"sent {a}"))
    for k in ("O", "X", "K"):
        for view in ("Home", "console"):
            out = lucy_mcp.dashboard_key(view, k)
            assert out.startswith("Error"), (view, k, out)
