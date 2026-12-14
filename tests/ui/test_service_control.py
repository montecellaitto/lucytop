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

def test_fixed_argv_and_never_touch_boundaries(settings):
    assert services.launchctl_argv("restart", GUI, LABEL) == ["launchctl", "kickstart", "-k", f"{GUI}/{LABEL}"]
    assert services.launchctl_argv("stop", GUI, LABEL) == ["launchctl", "bootout", f"{GUI}/{LABEL}"]
    assert services.launchctl_argv("start", GUI, LABEL, "/p/x.plist") == ["launchctl", "bootstrap", GUI, "/p/x.plist"]
    assert services.sudo_command("start", "com.example.d", "/Library/LaunchDaemons/a b.plist") == \
        "sudo launchctl bootstrap system '/Library/LaunchDaemons/a b.plist'"
    for label, domain, action, plist in (("x;rm -rf /", GUI, "stop", None), ("a b", GUI, "stop", None), ("-x", GUI, "stop", None),
                                         (LABEL, "gui/0" if UID else "gui/1", "stop", None), (LABEL, GUI, "start", None),
                                         (LABEL, GUI, "unload", None)):
        with pytest.raises(ValueError):
            services.launchctl_argv(action, domain, label, plist)
    for label in ("com.apple.WindowServerX", "com.apple.mdsync", "com.apple.metadata.mdsx", "io.lucytop.e2e.svc.1"):
        assert services.untouchable(label) is None, label   # prefixes match only at a label boundary
    settings(**{"services.never_touch_extra": ["com.example.precious"]})   # config only adds
    assert services.untouchable("com.example.precious.helper") and services.untouchable("com.apple.WindowServer")
    assert set(services.NEVER_TOUCH) <= set(services.never_touch())


# ---- every refusal: nothing runs ------------------------------------------------------------------------------------

def _plist(agent, how):
    import plistlib
    if how == "shared":
        agent.chmod(0o666)
    elif how == "other-label":
        agent.write_bytes(plistlib.dumps({"Label": "io.other"}))
    elif how in ("symlink", "missing"):
        agent.unlink()
        if how == "symlink":
            target = agent.parent/"elsewhere.plist"
            target.write_bytes(plistlib.dumps({"Label": LABEL}))
            agent.symlink_to(target)


REFUSALS = [   # (label, domain, action, the view's state, the live state, plist change, text)
    ("com.apple.WindowServer", "system", "restart", "running", "running", None, "never-touch"),
    ("com.apple.metadata.mds.scan", "system", "stop", "running", "running", None, "never-touch"),
    ("COM.APPLE.LOGINWINDOW", GUI, "restart", "running", "running", None, "never-touch"),
    ("com.apple.securityd", "system", "stop", "running", "running", None, "never-touch"),
    ("io.lucytop.collector", GUI, "restart", "running", "running", None, "never-touch"),
    ("io.lucytop.collector.test", GUI, "stop", "running", "running", None, "never-touch"),
    (LABEL, GUI, "restart", "running", "loaded", None, "Changed since last reading"),
    (LABEL, GUI, "stop", "loaded", "absent", None, "Changed since last reading"),
    (LABEL, GUI, "start", "absent", "running", None, "Changed since last reading"),
    ("com.example.d", "system", "stop", "running", "absent", None, "Changed since last reading"),
    (LABEL, GUI, "restart", "running", "broken", None, "could not re-check"),
    (LABEL, GUI, "start", "running", "running", None, "cannot start"),
    (LABEL, GUI, "stop", "absent", "absent", None, "cannot stop"),
    (LABEL, GUI, "start", "absent", "absent", "shared", "not owned by you alone"),
    (LABEL, GUI, "start", "absent", "absent", "other-label", "does not name the label"),
    (LABEL, GUI, "start", "absent", "absent", "symlink", "not a regular file"),
    (LABEL, GUI, "start", "absent", "absent", "missing", "no plist"),
    ("com.example.nothere", "system", "start", "absent", "absent", None, "no plist"),
]


@pytest.mark.parametrize("door", ["view", "voice"])
@pytest.mark.parametrize("label,domain,action,shown,live,plist,text", REFUSALS)
def test_refused_and_nothing_runs(fake, agent, monkeypatch, door, label, domain, action, shown, live, plist, text):
    monkeypatch.setattr(lucy_mcp, "lazy_put", lambda t: pytest.fail(f"typed {t}"))
    fake.set(label, live, domain)
    _plist(agent, plist)
    if door == "view":
        got = services.act(label, domain, action, shown, "control")
        assert not got.ok and text in got.text, got
        if text.startswith("Changed"):
            assert got.changed and got.state == live   # refreshed with the live state
        if text == "never-touch":
            assert fake.calls() == []   # refused before any launchctl call, even a print
    else:   # a voice's proposal reads the live state as the expected one: a changed state is caught at approval below
        out = lucy_mcp.service_control(label, domain, action)
        if text in ("Changed since last reading", "cannot start", "cannot stop"):
            assert out.startswith("OK") or "cannot" in out, out   # the voice files at the live state, or is refused
            if out.startswith("OK"):   # the service then changes before the owner approves: stale, nothing runs
                fake.set(label, shown if shown != live else ("absent" if live != "absent" else "running"), domain)
                with lucy_store.connect() as db:
                    (a,) = actions.listing(db)
                    with pytest.raises(ValueError):
                        actions.decide(db, a.id, "approve", "control")
                    assert actions.get(db, a.id).state in ("stale", "failed")
        else:
            assert out.startswith("Error") and (text in out or "could not read" in out), out
            with lucy_store.connect() as db:
                assert actions.listing(db, states=None) == []
    assert fake.changes() == []


# ---- one happy path per domain ------------------------------------------------------------------------------------

def test_user_agent_restart_stop_start(fake, agent):
    fake.set(LABEL, "running")
    for action, before, after in (("restart", "running", "running"), ("stop", "running", "absent"), ("start", "absent", "running")):
        got = services.act(LABEL, GUI, action, before, "control")
        assert got.ok and got.state == after, got
    assert fake.changes() == [f"launchctl kickstart -k {GUI}/{LABEL}", f"launchctl bootout {GUI}/{LABEL}",
                              f"launchctl bootstrap {GUI} {agent}"]
    calls = fake.calls()   # every change right after its re-check
    assert all(calls[i-1] == f"launchctl print {GUI}/{LABEL}" for i, c in enumerate(calls) if c.split()[1] != "print")
    import lucytop.plane.journal as lucy_journal
    lucy_journal.flush(5)
    with lucy_store.connect() as db:
        events = db.execute("SELECT source FROM events WHERE topic='service.action'").fetchall()
        rows = db.execute("SELECT source FROM journal WHERE text LIKE 'service %'").fetchall()
    assert len(events) == 3 and {e["source"] for e in events} == {"control"} and len(rows) == 3


def test_system_daemon_becomes_a_command_for_lazy(fake, monkeypatch):
    typed = []
    monkeypatch.setattr(lucy_mcp, "lazy_put", lambda text: typed.append(text) or "OK: at Lazy's prompt")
    fake.set("com.example.d", "running", "system")
    assert services.act("com.example.d", "system", "restart", "running", "control").ok
    assert typed == ["sudo launchctl kickstart -k system/com.example.d"] and fake.changes() == []   # never sudo here
    with lucy_store.connect() as db:
        (a,) = actions.listing(db, states=None, kinds="command")
    assert a.state == "done" and a.payload["service"]["label"] == "com.example.d" and a.payload["command"] == typed[0]


# ---- the ⚠ before every act ---------------------------------------------------------------------------------------

class Marks(list):
    def __call__(self, *args):
        self.append(args)
        return ""


ROWS = (("User 4242", LABEL), ("System · com.apple.WindowServer", "PID 77"), ("System · com.example.d", "inactive"))


def test_every_act_asks_first(fake, agent, monkeypatch):
    verbs = set(services.SERVICE_VERBS)
    assert verbs <= keys.DESTRUCTIVE and verbs <= keys.VOICE_REFUSED and {"O", "X", "E"} <= keys.voice_refused_keys()
    assert {k: keys.lookup("common", k) for k in "OXE"} == {"O": "start_service", "X": "stop_service", "E": "restart_service"}
    assert keys.check() == []
    fake.set(LABEL, "running")
    # the services view (Panel): ⚠ marked in @lucy_confirm, n cancels, y acts; never-touch refused before the ⚠
    marks = Marks()
    p = services.Panel(by="dashboard", pane="%9", tmux=marks)
    try:
        p.sel = ("com.apple.WindowServer", "system")
        assert p.key("X", ROWS) and p.confirm is None and "never-touch" in p.message
        p.sel = None
        assert p.move(ROWS, 1).label == LABEL and p.marked(ROWS) == ("User", LABEL)
        assert p.key("E", ROWS) and p.confirm is not None
        text = p.confirm.text
        assert all(w in text for w in ("⚠ Restart", LABEL, GUI)) and p.footer().startswith("⚠ y/n? ")
        assert p.key("n", ROWS) and p.confirm is None and fake.changes() == []
        p.key("E", ROWS)
        assert p.key("y", ROWS) and p.pending is not None
        p.pending[0].result(timeout=10)
        p.tick()
        assert fake.changes() == [f"launchctl kickstart -k {GUI}/{LABEL}"]
        p.marks.shutdown(wait=True)
        assert ("set-option", "-p", "-t", "%9", "@lucy_confirm", text) in marks
        assert marks[-1] == ("set-option", "-pu", "-t", "%9", "@lucy_confirm")
    finally:
        p.close()
    # Lucy Control's Running rows: refused before the ⚠, else asked, acted only after y
    import lucytop.ui.console as console
    import lucytop.ui.sections.running as running
    sec = running.Running()
    monkeypatch.setattr(sec, "read", lambda: sec.data)
    sec.data = {"extra": {"services": [services.Entry(LABEL, GUI, "running", 4242, "User", str(agent)),
                                       services.Entry("com.apple.WindowServer", "system", "running", 77, "System")]}}
    c = console.Console(sections=[sec], tmux=Marks(), pane="%9")
    try:
        c.current, c.rowkeys[1], c.sel[1] = 1, ["svc|system|com.apple.WindowServer", f"svc|{GUI}|{LABEL}"], "svc|system|com.apple.WindowServer"
        c.key("X")
        assert c.confirm is None and "never-touch" in c.message[0]
        c.sel[1] = f"svc|{GUI}|{LABEL}"
        c.key("E")
        assert c.confirm is not None and LABEL in c.confirm.text and fake.changes()[1:] == []
        c.key("y")
        import time
        end = time.monotonic()+10
        while len(fake.changes()) < 2 and time.monotonic() < end:
            c.tick()
            time.sleep(0.02)
        assert fake.changes()[1:] == [f"launchctl kickstart -k {GUI}/{LABEL}"]
    finally:
        c.close()


# ---- voices only propose ------------------------------------------------------------------------------------------

def test_voices_only_propose(fake, agent, monkeypatch):
    t = lucy_tools.CATALOG["service_control"]
    assert t.grade == "heavy" and t.roles == frozenset({"lucy", "luke"})
    assert "mcp__lucytop__service_control" not in lucy_panes.ALLOWED + lucy_panes.LUKE_ALLOWED
    assert "service" in actions.LUCY_REFUSED
    # dashboard_key never sends O, X or E
    for name, value in (("_viewer", lambda key: "%1"), ("_views", lambda: ["%1"]), ("_marked", lambda pane: ""),
                        ("_input_state", lambda pane: ""),
                        ("_modal", lambda pane: ""), ("tmux", lambda *a: pytest.fail(f"sent {a}"))):
        monkeypatch.setattr(lucy_mcp, name, value)
    assert all(lucy_mcp.dashboard_key(v, k).startswith("Error") for k in "OXE" for v in ("Home", "console"))
    # a user agent: a service Decision; Lucy's approve refused; the owner's runs act()
    fake.set(LABEL, "running")
    assert lucy_mcp.service_control(LABEL, GUI, "restart").startswith("OK: decision #")
    assert fake.changes() == []
    with lucy_store.connect() as db:
        (a,) = actions.listing(db, kinds="service")
        assert a.payload == {"label": LABEL, "domain": GUI, "action": "restart", "expected": "running"}
        for verb in ("approve", "reject"):   # hotfix: a voice never decides it either way
            with pytest.raises(ValueError, match="in Lucy Control"):
                actions.decide(db, a.id, verb, "lucy-prompt")
        import lucytop.ui.sections.decisions as decisions
        rows = decisions.Decisions()
        rows.data, rows.find = {}, lambda key: a if key == a.id else None
        assert rows.owner_only(a.id) and not rows.owner_only("nope")   # the console marks the row owner-only
        assert "restart done" in actions.decide(db, a.id, "approve", "control")
    assert fake.changes() == [f"launchctl kickstart -k {GUI}/{LABEL}"]
    # a system daemon: a command Decision holding the sudo line, typed into Lazy only after the owner's approval
    typed = []
    monkeypatch.setattr(lucy_mcp, "lazy_put", lambda text: typed.append(text) or "OK")
    fake.set("com.example.d", "running", "system")
    assert lucy_mcp.service_control("com.example.d", "system", "stop").startswith("OK")
    with lucy_store.connect() as db:
        (a,) = actions.listing(db, kinds="command")
        assert a.payload["command"] == "sudo launchctl bootout system/com.example.d" and typed == []
        with pytest.raises(ValueError, match="in Lucy Control"):
            actions.decide(db, a.id, "approve", "lucy-prompt")
        actions.decide(db, a.id, "approve", "control")
    assert typed == ["sudo launchctl bootout system/com.example.d"] and fake.changes()[1:] == []
