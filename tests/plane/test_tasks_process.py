"""The tasks process: its own lock and heartbeat, and the Supervisor child. Scratch HOME (autouse), the sandbox PATH
(failing curl/sudo/launchctl/systemctl fakes, no provider CLI); every wait is bounded; every child is stopped."""
import os
import signal
import subprocess
import sys
import threading
import time

import pytest

import lucytop.cli as app
import lucytop.plane.collector as collector
import lucytop.plane.service as lucy_service
import lucytop.plane.store as store
import lucytop.plane.tasks as tasks

LAUNCHER = os.path.join(app.REPO, "lucytop.py")


def until(test, limit=20.0):
    end = time.monotonic()+limit
    while time.monotonic() < end:
        if test():
            return True
        time.sleep(.1)
    return False


def gone(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    try:   # a zombie of ours (already exited) counts as gone
        return os.waitpid(pid, os.WNOHANG)[0] == pid
    except ChildProcessError:
        return False


def sandbox_env():
    path = os.environ["PATH"].split(os.pathsep)
    assert not any(os.path.exists(os.path.join(d, "claude")) and "sandbox" not in d for d in path)
    return {**os.environ, "LUCYTOP_SOCKET": "lt-test-tasks", "LUCYTOP_COLLECTOR_LABEL": "io.lucytop.collector.test"}


def test_tasks_scope_own_lock_and_heartbeat():
    argv = [sys.executable, LAUNCHER, "--collector", "run", "--scope", "tasks"]
    child = subprocess.Popen(argv, env=sandbox_env(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.PIPE, start_new_session=True)
    try:
        def beating():
            if not store.path().exists():
                return False
            with store.connect() as db:
                return store.alive(db, store.local_host(), 60, "tasks")
        assert until(beating), child.stderr.read1(4000) if child.poll() is not None else "no tasks heartbeat"
        assert (store.path().parent/"collector-tasks.lock").exists()
        with store.connect() as db:   # a tasks heartbeat never reads as "a collector is alive"
            assert not store.alive(db, store.local_host(), 60, ("all", "service", "interactive"))
        assert collector.lock("tasks") is None
        held = collector.lock("all")   # its own lock: the collector's is free
        assert held is not None
        held.close()
        second = subprocess.run(argv, env=sandbox_env(), capture_output=True, text=True, timeout=60)
        assert second.returncode == 0 and child.poll() is None
    finally:
        os.killpg(child.pid, signal.SIGTERM)
        child.wait(15)
    assert child.returncode is not None


def test_readers_and_service_ignore_tasks_heartbeat(monkeypatch):
    import lucytop.plane.readers as lucy_plane
    with store.connect() as db:
        store.beat(db, store.local_host(), 1, "tasks")
        assert store.alive(db, store.local_host(), 60)   # "all" still means any scope
    st = lucy_service.status(run=lambda *a, **k: subprocess.CompletedProcess(a, 1, "", ""), loaded=False)
    assert not st["alive"] and st["beat_age"] is None
    for path in ("src/lucytop/plane/readers.py", "src/lucytop/plane/service.py", "src/lucytop/core/install.py"):
        text = open(os.path.join(app.REPO, path), encoding="utf-8").read()
        assert "store.alive(" in text or "lucy_store.alive(" in text
        calls = [line for line in text.splitlines() if "alive(" in line and "def alive" not in line and "is_alive" not in line]
        assert calls and all('("all", "service"' in line and 'tasks' not in line for line in calls), (path, calls)


def sleeper(tmp_path, name="child"):
    """A child that appends its pid to a file, then sleeps (or exits at once when quick)."""
    pids = tmp_path/f"{name}.pids"
    code = f"import os,time\nopen({str(pids)!r},'a').write(str(os.getpid())+'\\n')\ntime.sleep(60)\n"
    return [sys.executable, "-c", code], pids


def started(pids):
    return [int(x) for x in pids.read_text().split()] if pids.exists() else []


def test_supervisor_restarts_child(tmp_path, settings):
    settings(tasks__restart_seconds=0.2, tasks__restart_max_seconds=30)
    pids = tmp_path/"quick.pids"
    argv = [sys.executable, "-c", f"import os\nopen({str(pids)!r},'a').write(str(os.getpid())+'\\n')\n"]
    stop = threading.Event()
    sup = tasks.Supervisor(argv, stop)
    sup.start()
    try:
        assert until(lambda: len(started(pids)) >= 3, 15)
        assert sup.delays[:2] == [0.2, 0.4]
    finally:
        stop.set()
        sup.join(10)
    assert not sup.is_alive()


def test_supervisor_stops_child_with_collector(tmp_path, monkeypatch, settings):
    settings(knowledge__enabled=False)   # the task runner alone (the librarian child: tests/knowledge/test_librarian_process.py)
    argv, pids = sleeper(tmp_path)
    monkeypatch.setattr(lucy_service, "argv", lambda scope="service", python=None: argv if scope == "tasks" else [])
    monkeypatch.setattr(collector, "supervise", collector.SUPERVISE)
    c = collector.Collector("h", {}, "all")
    stop = threading.Event()
    t = threading.Thread(target=c.run, args=(stop,), daemon=True)
    t.start()
    try:
        assert until(lambda: started(pids), 15)
        pid = started(pids)[0]
        monkeypatch.setattr(c, "idle", lambda: True)   # the viewer collector leaves: its child goes with it
        t.join(20)
        assert not t.is_alive() and until(lambda: gone(pid), 10)
    finally:
        stop.set()
        t.join(10)
        for pid in started(pids):
            if not gone(pid):
                os.kill(pid, signal.SIGKILL)


def test_tasks_disabled_no_child(tmp_path, monkeypatch, settings):
    settings(tasks__enabled=False, knowledge__enabled=False)
    argv, pids = sleeper(tmp_path)
    monkeypatch.setattr(lucy_service, "argv", lambda scope="service", python=None: argv)
    monkeypatch.setattr(collector, "supervise", collector.SUPERVISE)
    assert collector.supervise(threading.Event()) is None
    c = collector.Collector("h", {}, "all")
    stop = threading.Event()
    threading.Timer(1.5, stop.set).start()
    c.run(stop)
    assert started(pids) == []


def test_interactive_scope_has_no_child(tmp_path, monkeypatch):
    argv, pids = sleeper(tmp_path)
    monkeypatch.setattr(lucy_service, "argv", lambda scope="service", python=None: argv)
    monkeypatch.setattr(collector, "supervise", collector.SUPERVISE)
    c = collector.Collector("h", {}, "interactive")
    stop = threading.Event()
    threading.Timer(1.0, stop.set).start()
    c.run(stop)
    assert started(pids) == []
