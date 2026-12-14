"""The librarian process (plan 29 Task 7): its own lock and heartbeat (scope librarian), started by the collector's
Supervisor child list when knowledge.enabled, the first-start pass in order with progress events, pause, and the
collector's alive() callers never counting its heartbeat. Scratch HOME (autouse); fakes only; every child stopped."""
import json
import os
import signal
import subprocess
import sys
import threading
import time

import pytest

import lucytop.cli as app
import lucytop.core.config as lucy_config
import lucytop.knowledge.librarian as lucy_librarian
import lucytop.knowledge.library as lucy_library
import lucytop.plane.collector as collector
import lucytop.plane.pause as lucy_pause
import lucytop.plane.service as lucy_service
import lucytop.plane.store as store

LAUNCHER = os.path.join(app.REPO, "lucytop.py")


@pytest.fixture(autouse=True)
def quick_init(settings, monkeypatch):
    """Plan 35 T14: a librarian's first start runs the initialization recipe init.all (its indexer order is the old
    first pass). Here idle-gated steps never wait for idle, and the baseline jobs are stubs (no Machine.md build)."""
    import lucytop.knowledge.init as lucy_init
    settings(init__idle_wait_minutes=0)
    for name in list(lucy_init.JOBS):
        monkeypatch.setitem(lucy_init.JOBS, name, lambda runner, args: (0, "stub"))


def until(test, limit=20.0):
    end = time.monotonic()+limit
    while time.monotonic() < end:
        if test():
            return True
        time.sleep(.05)
    return False


def gone(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    try:
        return os.waitpid(pid, os.WNOHANG)[0] == pid
    except ChildProcessError:
        return False


def quiet_settings(tmp_path):
    """Personal overrides (read by child processes too) pointing every indexer at empty scratch folders."""
    empty = tmp_path/"empty"
    empty.mkdir(exist_ok=True)
    knowledge = {"roots": [str(empty)], "app_dirs": [str(empty)], "doc_dirs": [str(empty)], "settings_dirs": [str(empty)],
                 "settings_files": [], "lucytop_docs": []}
    folder = lucy_config.data_dir()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    (folder/"settings.yaml").write_text(json.dumps({"lucytop.yaml": {"knowledge": knowledge}}))
    lucy_config.reset()


class Recorder:
    """A registry entry that records the order it ran in and reports progress like an indexer."""
    def __init__(self, name, log, sources=3, gate=None):
        self.name, self.log, self.sources, self.gate = name, log, sources, gate

    def run(self, db, stop):
        self.log.append(self.name)
        if self.gate is not None:
            self.gate(self.name)
        return {"seen": self.sources, "changed": self.sources, "removed": 0, "errors": 0}


def registry(log, gate=None):
    return {n: Recorder(n, log, gate=gate) for n in ("usage", "filemap", "settings", "apps", "manuals", "lucytop")}


def events(topic):
    with store.connect() as db:
        return [{"topic": t, **json.loads(p)} for t, p in
                db.execute("SELECT topic, payload FROM events WHERE topic=? ORDER BY id", (topic,))]


def librarian_thread(lib):
    stop = threading.Event()
    t = threading.Thread(target=lib.run, args=(stop,), daemon=True)
    t.start()
    return stop, t


def test_first_start_order_and_progress_events():
    log = []
    lib = lucy_librarian.Librarian("h", registry=registry(log), embedder=None)
    stop, t = librarian_thread(lib)
    try:
        assert until(lambda: lib.first_done.is_set(), 20)
    finally:
        stop.set()
        t.join(10)
    assert log == ["manuals", "apps", "settings", "lucytop", "filemap", "usage"]   # summaries: the librarian's own step
    done = [e for e in events("knowledge.progress") if e["done"] == e["total"] and not e.get("step")]   # not init's own
    assert [e["indexer"] for e in done] == log+["summaries"]
    with store.connect() as db:
        assert store.alive(db, "h", 60, "librarian")
    with lucy_library.connect() as kdb:
        assert lucy_library.meta(kdb, "first_pass")


def test_progress_rate_limited(settings):
    settings(knowledge__progress_seconds=3600)
    lib = lucy_librarian.Librarian("h", registry={}, embedder=None)
    for n in range(50):
        lib.progress("manuals", {"seen": n, "changed": n, "removed": 0, "errors": 0})
    assert len(events("knowledge.progress")) == 1


def test_pause_stops_indexing_until_resumed():
    log = []
    with store.connect() as db:
        lucy_pause.on(db, "control")
    lib = lucy_librarian.Librarian("h", registry=registry(log), embedder=None)
    stop, t = librarian_thread(lib)
    try:
        assert until(lambda: lib.beats >= 1, 10)
        assert log == [] and not lib.first_done.is_set()          # paused: no indexing, no embedding
        with store.connect() as db:
            lucy_pause.off(db, "control")
        assert until(lambda: lib.first_done.is_set(), 20)
    finally:
        stop.set()
        t.join(10)
    assert log[0] == "manuals"


def test_pause_mid_pass_halts_and_resumes():
    log, paused = [], threading.Event()

    def gate(name):
        if name == "apps" and not paused.is_set():
            paused.set()
            with store.connect() as db:
                lucy_pause.on(db, "control")
    lib = lucy_librarian.Librarian("h", registry=registry(log, gate), embedder=None)
    stop, t = librarian_thread(lib)
    try:
        assert until(lambda: paused.is_set(), 10)
        assert until(lambda: lib.halted, 10)
        assert not lib.first_done.is_set() and "settings" not in log
        with store.connect() as db:
            lucy_pause.off(db, "control")
        assert until(lambda: lib.first_done.is_set(), 20)
    finally:
        stop.set()
        t.join(10)
    assert log[-4:] == ["settings", "lucytop", "filemap", "usage"]


def test_reindex_event_reruns_one_indexer():
    log = []
    lib = lucy_librarian.Librarian("h", registry=registry(log), embedder=None)
    stop, t = librarian_thread(lib)
    try:
        assert until(lambda: lib.first_done.is_set(), 20)
        with store.connect() as db:
            lucy_librarian.reindex(db, "apps")
        assert until(lambda: log.count("apps") == 2, 20)
    finally:
        stop.set()
        t.join(10)
    assert log.count("manuals") == 1


def test_supervisor_starts_librarian_when_enabled(tmp_path, monkeypatch, settings):
    started = tmp_path/"argv.log"
    code = f"import sys,time\nopen({str(started)!r},'a').write(sys.argv[1]+'\\n')\ntime.sleep(60)\n"
    monkeypatch.setattr(lucy_service, "argv", lambda scope="service", python=None: [sys.executable, "-c", code, scope])
    monkeypatch.setattr(collector, "supervise", collector.SUPERVISE)
    assert ("librarian", "knowledge.enabled") in [(n, k) for n, k in collector.CHILDREN]
    settings(tasks__enabled=False, knowledge__enabled=True)
    stop = threading.Event()
    children = collector.supervise(stop)
    try:
        assert until(lambda: started.exists() and started.read_text().split() == ["librarian"], 15)
        assert [c.name for c in children] == ["lucytop-librarian-supervisor"]
        pid = children[0].proc.pid
    finally:
        stop.set()
        for c in children:
            c.join(10)
    assert until(lambda: gone(pid), 10)
    settings(knowledge__enabled=False)
    assert collector.supervise(threading.Event()) is None


def test_librarian_restart_keys(tmp_path, settings):
    settings(librarian__restart_seconds=0.2, librarian__restart_max_seconds=30)
    pids = tmp_path/"quick.pids"
    argv = [sys.executable, "-c", f"import os\nopen({str(pids)!r},'a').write(str(os.getpid())+'\\n')\n"]
    stop = threading.Event()
    import lucytop.plane.tasks as tasks
    sup = tasks.Supervisor(argv, stop, name="librarian")
    sup.start()
    try:
        assert until(lambda: pids.exists() and len(pids.read_text().split()) >= 3, 15)
        assert sup.delays[:2] == [0.2, 0.4]
    finally:
        stop.set()
        sup.join(10)


def test_librarian_heartbeat_not_collector_alive():
    """The collector's alive() callers pass explicit scopes (plan 20): a librarian heartbeat never reads as a collector."""
    with store.connect() as db:
        store.beat(db, store.local_host(), 1, "librarian")
        assert store.alive(db, store.local_host(), 60)
        assert not store.alive(db, store.local_host(), 60, ("all", "service", "interactive"))
    st = lucy_service.status(run=lambda *a, **k: subprocess.CompletedProcess(a, 1, "", ""), loaded=False)
    assert not st["alive"]


def test_alive_callers_ignore_librarian():
    for path in ("src/lucytop/plane/readers.py", "src/lucytop/plane/service.py", "src/lucytop/core/install.py", "src/lucytop/cli.py"):
        text = open(os.path.join(app.REPO, path), encoding="utf-8").read()
        calls = [line for line in text.splitlines() if "alive(" in line and "def alive" not in line and "is_alive" not in line]
        assert calls and all(('"all"' in line or '"service"' in line) and "librarian" not in line for line in calls), (path, calls)


@pytest.mark.slow
def test_librarian_own_lock_and_heartbeat(tmp_path):
    quiet_settings(tmp_path)
    argv = [sys.executable, LAUNCHER, "--collector", "run", "--scope", "librarian"]
    env = {**os.environ, "LUCYTOP_SOCKET": "lt-test-librarian", "LUCYTOP_COLLECTOR_LABEL": "io.lucytop.collector.test"}
    child = subprocess.Popen(argv, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                             start_new_session=True)
    try:
        def beating():
            if not store.path().exists():
                return False
            with store.connect() as db:
                return store.alive(db, store.local_host(), 60, "librarian")
        assert until(beating, 60), child.stderr.read1(4000) if child.poll() is not None else "no librarian heartbeat"
        assert (store.path().parent/"collector-librarian.lock").exists()
        assert collector.lock("librarian") is None                # never spawned twice
        held = collector.lock("all")
        assert held is not None
        held.close()
        second = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=60)
        assert second.returncode == 0 and child.poll() is None
        assert until(lambda: lucy_librarian.status(0.5).get("up"), 30)   # the recall socket answers
    finally:
        os.killpg(child.pid, signal.SIGTERM)
        child.wait(20)
    assert child.returncode is not None


def test_librarian_tunables_in_schema_and_readme():
    schema = lucy_config.schema()
    readme = (lucy_config.ROOT/"config/README.md").read_text(encoding="utf-8")
    keys = ("enabled", "recall_wait", "fallback_wait", "max_clients", "client_seconds", "sweep_hours", "progress_seconds",
            "access_flush_seconds", "recall_candidates", "query_terms", "rrf_k", "w_recency", "w_importance", "hit_chars")
    for key in keys:
        entry = schema[f"lucytop.yaml:knowledge.{key}"]
        assert lucy_config.validate_value(entry, lucy_config.get("knowledge."+key)) == lucy_config.get("knowledge."+key)
        assert f"`{key}`" in readme, key
    for kind, days in lucy_config.get("knowledge.half_life_days").items():
        assert lucy_config.validate_value(lucy_config.spec(f"lucytop.yaml:knowledge.half_life_days.{kind}"), days) == days
    for key in ("restart_seconds", "restart_max_seconds"):
        assert lucy_config.validate_value(schema[f"lucytop.yaml:librarian.{key}"], lucy_config.get("librarian."+key))
        assert f"`librarian.{key}`" in readme


class Writer:
    """A registry entry that writes and embeds docs like an indexer (embed outside the write transaction)."""
    def __init__(self, name, emb, docs):
        self.name, self.emb, self.docs = name, emb, docs

    def run(self, db, stop):
        for id, text in self.docs:
            missing = lucy_library.upsert_doc(db, {"id": id, "ref": id, "kind": "manual", "source": self.name, "title": id,
                                                   "hard": 1}, [text], model=self.emb.model)
            if missing:
                lucy_library.put_vecs(db, self.emb.model, missing, self.emb.embed(list(lucy_library.texts(db, missing).values())))
        return {"seen": len(self.docs), "changed": len(self.docs), "removed": 0, "errors": 0}


def test_librarian_serves_recall_and_keeps_the_snapshot(fake_embedder):
    import lucytop.knowledge.recall as lucy_recall
    reg = {"manuals": Writer("manuals", fake_embedder, [("m:ls", "ls lists directory contents"), ("m:cp", "cp copies files")])}
    lib = lucy_librarian.Librarian("h", registry=reg, embedder=fake_embedder)
    stop, t = librarian_thread(lib)
    try:
        assert until(lambda: lib.first_done.is_set(), 20)
        assert lib.engine.size == 2
        hits = lucy_recall.recall("lists directory contents", agent="lucy")
        assert lucy_recall.notice() == "" and hits[0]["id"] == "m:ls" and hits[0]["why"] == "both"
        st = lucy_librarian.status(1.0)
        assert st["up"] and (st["mind"] == "running" or st["mind"].startswith("retrying"))
        assert "hypotheses" in st                         # count against the cap, for the Knowledge row (Task 13)
    finally:
        stop.set()
        t.join(10)
    assert lucy_librarian.snapshot_path().is_file() and oct(lucy_librarian.snapshot_path().stat().st_mode & 0o777) == "0o600"
    with lucy_library.connect() as kdb:   # the recalled chunk's last_access was bumped (flushed at stop)
        assert kdb.execute("SELECT last_access > at FROM chunks WHERE doc='m:ls'").fetchone()[0] == 1
    again = lucy_librarian.Librarian("h", registry=reg, embedder=fake_embedder)
    kdb = lucy_library.connect()
    try:
        again._load_engine(kdb)
        assert again.engine.size == 2 and again.sync(kdb) == (0, 0)   # loaded from the snapshot: nothing to add
    finally:
        kdb.close()


def test_background_io_policy(monkeypatch):
    class Libc:
        def __init__(self, rc):
            self.calls, self.rc = [], rc

        def setiopolicy_np(self, *args):
            self.calls.append(args)
            return self.rc
    ok = Libc(0)
    assert lucy_librarian.background_io(ok) is True
    assert ok.calls == [(lucy_librarian.IOPOL_TYPE_DISK, lucy_librarian.IOPOL_SCOPE_PROCESS, lucy_librarian.IOPOL_THROTTLE)]
    assert lucy_librarian.background_io(Libc(-1)) is False
    assert lucy_librarian.background_io(object()) is False             # no such call: silently unthrottled
    monkeypatch.setattr(sys, "platform", "linux")
    assert lucy_librarian.background_io() is False


def test_main_lowers_cpu_and_io_priority(monkeypatch):
    seen = []
    monkeypatch.setattr(os, "nice", lambda n: seen.append(("nice", n)))
    monkeypatch.setattr(lucy_librarian, "background_io", lambda: seen.append(("io",)) or True)
    monkeypatch.setattr(lucy_librarian.Librarian, "run", lambda self, stop: seen.append(("run", os.getcwd())))
    here = os.getcwd()
    try:
        lucy_librarian.main("h", threading.Event())
    finally:
        os.chdir(here)
    assert seen[:2] == [("nice", 10), ("io",)] and "lucy-librarian-" in seen[2][1]


def test_snapshot_debounced_and_counted(fake_embedder, settings, monkeypatch):
    """design 37 R3: the vector snapshot is saved at most every knowledge.snapshot_seconds (and at shutdown), never
    after each batch, and the .npz counts towards knowledge.max_mb."""
    import lucytop.knowledge.engine as lucy_engine
    settings(knowledge__snapshot_seconds=600)
    saves, real = [], lucy_engine.NumpyEngine.save
    monkeypatch.setattr(lucy_engine.NumpyEngine, "save", lambda self, path: saves.append(path) or real(self, path))
    clock = [1000.0]
    lib = lucy_librarian.Librarian("h", embedder=fake_embedder)
    lib.monotonic = lambda: clock[0]
    lib._saved = clock[0]
    kdb = lucy_library.connect()
    try:
        lib._load_engine(kdb)
        writer = Writer("manuals", fake_embedder, [])
        for i in range(3):   # three batches, each changing the engine
            writer.docs = [(f"m:{i}", f"tool number {i} does things")]
            writer.run(kdb, lambda: False)
            assert lib.sync(kdb) == (1, 0)
        assert saves == [] and lib.dirty == {"fast"}
        clock[0] += 599
        lib.save_snapshots()
        assert saves == []
        before = lucy_library.used_mb(kdb)
        clock[0] += 2
        lib.save_snapshots()
        assert len(saves) == 1 and lib.dirty == set()
        size = lucy_librarian.snapshot_path().stat().st_size
        assert lucy_library.used_mb(kdb) == pytest.approx(before+size/(1 << 20))   # the .npz counts towards the cap
        clock[0] += 10_000
        lib.save_snapshots()
        assert len(saves) == 1                       # nothing changed: nothing written
        writer.docs = [("m:last", "one more tool")]
        writer.run(kdb, lambda: False)
        lib.sync(kdb)
        lib.save_snapshots(force=True)               # shutdown
        assert len(saves) == 2
    finally:
        kdb.close()
