"""Initialization recipes (plan 35 T14, execution correction 9; owner direction: not hard-coded): config/data/init/*.yaml
as plan 20 chains of catalog tool steps, run by the librarian one step at a time with a resumable cursor, once on first
start, with the one consent Decision, F12, the idle gate, progress events, narrated thoughts and a journal entry per
step. Scratch HOME (autouse); fakes only: no download, no Machine.md build, no real indexer pass."""
import json
import threading
import time

import pytest

import lucytop.core.config as lucy_config
import lucytop.knowledge.init as lucy_init
import lucytop.knowledge.librarian as lucy_librarian
import lucytop.knowledge.library as lucy_library
import lucytop.llm.tools as lucy_tools
import lucytop.plane.actions as lucy_actions
import lucytop.plane.pause as lucy_pause
import lucytop.plane.store as store

INDEXERS = ("manuals", "apps", "settings", "lucytop", "filemap", "usage")


def until(test, limit=20.0):
    end = time.monotonic()+limit
    while time.monotonic() < end:
        if test():
            return True
        time.sleep(.05)
    return False


class Recorder:
    def __init__(self, name, log, gate=None):
        self.name, self.log, self.gate = name, log, gate

    def run(self, db, stop):
        self.log.append(self.name)
        if self.gate is not None:
            self.gate(self.name)
        return {"seen": 3, "changed": 3, "removed": 0, "errors": 0}


def registry(log, gate=None):
    return {n: Recorder(n, log, gate) for n in INDEXERS}


@pytest.fixture(autouse=True)
def quick(settings, monkeypatch):
    """Idle-gated steps never wait; the baseline jobs only record that they ran."""
    jobs = []
    settings(init__idle_wait_minutes=0)
    for name in list(lucy_init.JOBS):
        monkeypatch.setitem(lucy_init.JOBS, name, lambda runner, args, name=name: (jobs.append(name), (7, f"{name} ran"))[1])
    return jobs


def run_lib(lib):
    stop = threading.Event()
    t = threading.Thread(target=lib.run, args=(stop,), daemon=True)
    t.start()
    return stop, t


def meta(key):
    with store.connect() as db:
        return lucy_init.meta(db, key)


def journal(text):
    with store.connect() as db:
        return [r[0] for r in db.execute("SELECT text FROM journal WHERE source='librarian' AND text LIKE ? ORDER BY id", (f"%{text}%",))]


def personal(stem, text):
    lucy_config.data_dir().mkdir(mode=0o700, parents=True, exist_ok=True)
    folder = lucy_config.data_dir()/"init"
    folder.mkdir(mode=0o700, exist_ok=True)
    (folder/f"{stem}.yaml").write_text(text)
    return folder/f"{stem}.yaml"


def shipped(stem):
    return (lucy_config.ROOT/lucy_init.DIR/f"{stem}.yaml").read_text()


# -- the plan's tests --------------------------------------------------------------------------------------------------

def test_init_all_orders_steps(quick):
    good, bad = lucy_init.load_all()
    assert not bad and {"init.all", "init.machine", "init.apps", "init.manuals", "init.settings", "init.files", "init.lucytop"} <= set(good)
    name, steps = lucy_init.plan("all")
    assert name == "init.all"
    assert [s.id for s in steps] == ["job:collector_pass", "job:summary_build", "job:machine_md", "index:manuals", "index:apps",
                                     "index:settings", "index:lucytop", "index:filemap", "index:usage", "index:summaries"]
    log = []
    lib = lucy_librarian.Librarian("h", registry=registry(log), embedder=None)
    stop, t = run_lib(lib)
    try:
        assert until(lambda: lib.first_done.is_set(), 20)
    finally:
        stop.set()
        t.join(10)
    assert quick == ["collector_pass", "summary_build", "machine_md"] and log == list(INDEXERS)
    with store.connect() as db:
        progress = [json.loads(p) for (p,) in db.execute("SELECT payload FROM events WHERE topic='knowledge.progress'")]
    ours = [p for p in progress if p.get("step")]
    assert [p["done"] for p in ours] == list(range(1, 11)) and all(p["indexer"] == "init.all" and p["total"] == 10 for p in ours)
    assert len(journal("init init.all: ")) >= 20                          # every step: started and done
    assert any("init indexed 3 apps" in line for line in __import__("lucytop.knowledge.monologue", fromlist=["x"]).thoughts())
    with lucy_library.connect() as kdb:
        assert lucy_library.meta(kdb, "first_pass")


def test_init_resumes_after_interrupt(quick):
    log, stop = [], threading.Event()
    lib = lucy_librarian.Librarian("h", registry=registry(log, lambda n: stop.set() if n == "apps" else None), embedder=None)
    t = threading.Thread(target=lib.run, args=(stop,), daemon=True)
    t.start()
    t.join(20)   # the librarian stops in the middle of the apps step
    assert not t.is_alive()
    cur = meta(lucy_init.CURSOR)
    assert cur and cur["recipe"] == "init.all" and "index:manuals" in cur["done"] and "index:apps" not in cur["done"]
    assert meta(lucy_init.DONE) is None
    log.clear()
    quick.clear()
    again = lucy_librarian.Librarian("h", registry=registry(log), embedder=None)
    stop, t = run_lib(again)
    try:
        assert until(lambda: again.first_done.is_set(), 20)
    finally:
        stop.set()
        t.join(10)
    assert log == ["apps", "settings", "lucytop", "filemap", "usage"] and quick == []   # done steps are not re-run
    assert meta(lucy_init.CURSOR) is None and meta(lucy_init.DONE)
    assert journal("resumes at index:apps")


def test_init_first_start_once(quick):
    log = []
    lib = lucy_librarian.Librarian("h", registry=registry(log), embedder=None)
    stop, t = run_lib(lib)
    try:
        assert until(lambda: lib.first_done.is_set(), 20)
    finally:
        stop.set()
        t.join(10)
    done = meta(lucy_init.DONE)
    assert done["recipe"] == "init.all" and done["by"] == "first-start"
    log.clear()
    again = lucy_librarian.Librarian("h", registry=registry(log), embedder=None)
    stop, t = run_lib(again)
    try:
        assert until(lambda: again.beats >= 2, 10) and until(lambda: again.init is not None, 5)
        time.sleep(1)   # several loop turns: nothing starts
        assert log == [] and not again.init.active and again.queue == []
    finally:
        stop.set()
        t.join(10)
    assert meta(lucy_init.DONE) == done


def test_init_without_consent_keyword_only(quick):
    log = []
    lib = lucy_librarian.Librarian("h", registry=registry(log), embedder=None)
    stop, t = run_lib(lib)
    try:
        assert until(lambda: lib.first_done.is_set(), 20)
    finally:
        stop.set()
        t.join(10)
    c = meta(lucy_init.CONSENT)
    with store.connect() as db:
        a = lucy_actions.get(db, c["action"])
    assert a.kind == "model" and a.state == "proposed" and a.payload["verb"] == "install"
    assert a.payload["folders"] == ["~/Desktop", "~/Documents", "~/Downloads"] and "macOS may ask" in a.payload["why"]
    assert meta(lucy_init.DONE)["keyword_only"] is True
    assert journal("init runs keyword-only: the MiniLM download waits for your yes")
    assert log == list(INDEXERS)                                           # it ran anyway, keyword-only
    with store.connect() as db:   # the owner says no: it stays keyword-only and says so; Lucy may never approve it
        with pytest.raises(ValueError):
            lucy_actions.decide(db, a.id, "approve", "lucy-prompt")
        lucy_actions.decide(db, a.id, "reject", "control")
    lib2 = lucy_librarian.Librarian("h", registry={}, embedder=None)
    lib2.init = lucy_init.Runner(lib2)
    assert lib2.init.consent_step(None) is False
    assert meta(lucy_init.CONSENT)["state"] == "declined" and journal("recall stays keyword-only")


def test_init_paused_by_f12(quick):
    log = []
    with store.connect() as db:
        lucy_pause.on(db, "control")
    lib = lucy_librarian.Librarian("h", registry=registry(log), embedder=None)
    stop, t = run_lib(lib)
    try:
        assert until(lambda: lib.beats >= 2, 10)
        time.sleep(1)
        assert log == [] and quick == [] and meta(lucy_init.CURSOR)["done"] == []   # paused: no step starts
        with store.connect() as db:
            lucy_pause.off(db, "control")
        assert until(lambda: lib.first_done.is_set(), 20)
    finally:
        stop.set()
        t.join(10)
    assert log == list(INDEXERS)


# -- not hard-coded (owner direction) ----------------------------------------------------------------------------------

EXTRA = """name: init_extra
purpose: an extra recipe
role: task
inputs: {}
steps:
  - {tool: init_step, args: {index: settings, narrate: "extra saw $seen"}}
"""


def test_new_init_recipe_file_is_picked_up_and_removed_one_disappears(tmp_path, monkeypatch):
    path = personal("extra", EXTRA)
    assert "init.extra" in lucy_init.recipes() and [s.id for s in lucy_init.plan("extra")[1]] == ["index:settings"]
    path.unlink()
    assert "init.extra" not in lucy_init.recipes()
    with pytest.raises(ValueError, match="unknown initialization recipe"):
        lucy_init.plan("extra")
    root = tmp_path/"checkout"   # the shipped folder is discovered too: a copy without manuals.yaml, plus a new file
    (root/lucy_init.DIR).mkdir(parents=True)
    (root/"config/data/schemas").mkdir(parents=True, exist_ok=True)
    (root/lucy_init.SCHEMA).write_text((lucy_config.ROOT/lucy_init.SCHEMA).read_text())
    (root/"config/lucytop.yaml").write_text((lucy_config.ROOT/"config/lucytop.yaml").read_text())
    (root/"config/data/schemas/chains.yaml").write_text((lucy_config.ROOT/"config/data/schemas/chains.yaml").read_text())
    for stem in ("apps", "settings"):
        (root/lucy_init.DIR/f"{stem}.yaml").write_text(shipped(stem))
    (root/lucy_init.DIR/"extra.yaml").write_text(EXTRA)
    monkeypatch.setattr(lucy_config, "ROOT", root)
    lucy_config.base.cache_clear()
    try:
        assert set(lucy_init.recipes()) == {"init.apps", "init.settings", "init.extra"}
    finally:
        monkeypatch.undo()
        lucy_config.base.cache_clear()


def test_broken_override_refused_shipped_kept():
    personal("apps", shipped("apps").replace("index: apps", "index: nowhere"))
    good, bad = lucy_init.load_all()
    assert [s.id for s in lucy_init.plan("apps")[1]] == ["index:apps", "index:manuals"]   # the shipped one works
    assert any("unknown indexer 'nowhere'" in w for w in bad["init.apps"])
    with pytest.raises(ValueError, match="refused"):
        lucy_init.check_text("init/apps.yaml", shipped("apps").replace("index: apps", "index: nowhere"))
    personal("ghost", "name: init_ghost\nrole: task\nsteps: [{tool: init_step, args: {job: format_disk}}]\n")
    with pytest.raises(ValueError, match="refused: yours: step 1: unknown job"):
        lucy_init.plan("ghost")
    out = []
    lucy_init.run_cli("", type("O", (), {"write": lambda self, s: out.append(s)})())
    assert "init.apps (yours) refused" in "".join(out)


@pytest.mark.parametrize("step, why", [
    ("{tool: run_command, args: {cmd: 'rm -rf ~'}}", "a command tool"),
    ("{tool: sh, args: {cmd: ls}}", "not in the tool catalog"),
    ("{tool: read_file, args: {path: /etc/passwd}}", "a heavy tool"),
    ("{tool: task_run, args: {name: x}}", "not a task tool"),
    ("{tool: init_step, args: {index: apps, path: /tmp}}", "unknown argument path"),
    ("{tool: init_step, args: {job: machine_md, index: apps}}", "exactly one of"),
    ("{if: 'true', then: [{tool: init_step, args: {index: apps}}]}", "only tool steps"),
])
def test_recipe_cannot_call_non_catalog_or_shell(step, why):
    text = f"name: init_bad\npurpose: x\nrole: task\ninputs: {{}}\nsteps:\n  - {step}\n"
    with pytest.raises(ValueError) as got:
        lucy_init.check_text("init/bad.yaml", text)
    assert why in str(got.value) or why.replace("a command tool", "command") in str(got.value), str(got.value)
    with pytest.raises(ValueError):
        lucy_init.check_text("../etc/bad.yaml", text)


# -- the doors -------------------------------------------------------------------------------------------------------

def test_init_doors_cli_lucy_and_chain_step():
    import lucytop.lucy.mcp as lucy_mcp
    out = []
    w = type("O", (), {"write": lambda self, s: out.append(s)})()
    assert lucy_init.run_cli("apps", w) == 0 and "init.apps" in "".join(out)
    assert lucy_init.run_cli("nope", w) == 2
    assert lucy_mcp.chain_run("init.files").startswith("OK: asked the librarian to run init.files")
    t = lucy_tools.CATALOG["init_step"]
    assert t.grade == "light" and t.roles == frozenset({"task"}) and "mcp__lucytop__init_step" not in lucy_tools.allowed("lucy")
    assert lucy_tools.dispatch("init_step", {"recipe": "init.settings"}).startswith("OK")
    with store.connect() as db:
        names = [json.loads(p)["name"] for (p,) in db.execute("SELECT payload FROM events WHERE topic='init.run' ORDER BY id")]
        assert names == ["init.apps", "init.files", "init.settings"]
        assert db.execute("SELECT COUNT(*) FROM journal WHERE text LIKE 'init % asked%'").fetchone()[0] == 3
    status = []
    lucy_init.run_cli("", type("O", (), {"write": lambda self, s: status.append(s)})())
    assert "first baseline: not done yet" in "".join(status)


def test_recipe_edited_through_settings_and_drafted_by_lucy():
    import lucytop.lucy.drafts as lucy_drafts
    import lucytop.lucy.settings as lucy_settings
    text = shipped("settings").replace("init indexed $seen settings files", "init read $seen settings files")
    assert lucy_settings.file_text("init/settings.yaml") == shipped("settings")
    d = lucy_drafts.create("file", "init/settings.yaml", text, "say read instead of indexed")
    lucy_drafts.apply(d.id)
    assert lucy_settings.file_text("init/settings.yaml") == text
    assert lucy_init.plan("settings")[1][0].args["narrate"] == "init read $seen settings files"
    with store.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM versions WHERE kind='init:settings' AND active=1").fetchone()[0] == 1
    with pytest.raises(ValueError):
        lucy_drafts.create("file", "init/settings.yaml", "name: init_settings\nsteps: [{tool: run_command}]\n", "x")
    lucy_init.reset("init/settings.yaml")
    assert lucy_settings.file_text("init/settings.yaml") == shipped("settings")


def test_approved_consent_installs_through_the_install_path(monkeypatch, fake_embedder):
    calls = []
    monkeypatch.setattr(lucy_init, "install_model", lambda: (calls.append(1), (True, ["knowledge model minilm"]))[1])
    lib = lucy_librarian.Librarian("h", registry={}, embedder=None)
    lib.init = lucy_init.Runner(lib)
    monkeypatch.setattr(lib, "load_model", lambda kdb: setattr(lib, "engine", object()))
    with store.connect() as db:
        aid = lucy_actions.propose(db, "model", "Initialize", "spends", "librarian", {"verb": "install", "model": "minilm"})
        lucy_init.put(db, lucy_init.CONSENT, {"action": aid, "state": "asked"})
        lucy_actions.decide(db, aid, "approve", "control")
    assert lib.init.consent_step(None) is False and until(lambda: not lib.init.installing[0].is_alive(), 5)
    assert lib.init.consent_step(None) is True and calls == [1]
    with store.connect() as db:
        assert lucy_actions.get(db, aid).state == "done"
    assert meta(lucy_init.CONSENT)["state"] == "installed"


def test_init_tunables_in_schema_and_readme():
    schema = lucy_config.schema()
    readme = (lucy_config.ROOT/"config/README.md").read_text(encoding="utf-8")
    for key in ("first_start", "idle_wait_minutes", "step_seconds"):
        entry = schema[f"lucytop.yaml:init.{key}"]
        assert lucy_config.validate_value(entry, lucy_config.get("init."+key)) == lucy_config.get("init."+key)
        assert f"`init.{key}`" in readme
