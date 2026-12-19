import os
import threading
import base64

import pytest

from lucytop.plane import api, collector, daemon, service, store, tasks
from tests.helpers import until


def test_login_service_runs_daemon_children_keep_their_scopes():
    assert service.argv()[2:] == ["--daemon", "run"]
    assert service.argv("session")[2:] == ["--collector", "run", "--scope", "session"]


def test_managed_collector_never_hosts_bus_or_children(monkeypatch):
    def forbidden(*args):
        pytest.fail("a daemon child must not start daemon services")
    monkeypatch.setattr(collector.Collector, "_bus", forbidden)
    monkeypatch.setattr(collector, "supervise", forbidden)
    monkeypatch.setattr(collector, "start_backups", forbidden)
    monkeypatch.setattr(collector.Collector, "_logs", forbidden)
    with store.connect():
        pass
    machine = collector.Collector(store.local_host(), {}, "service")
    stop = threading.Event()
    stop.set()
    machine.run(stop, managed=True)


def test_daemon_supervises_machine_and_enabled_children(tmp_path, monkeypatch, settings):
    settings(**{"session.enabled":True, "tasks.enabled":False, "knowledge.enabled":False})
    started = []
    class Child:
        def __init__(self, argv, stop, name):
            self.argv, self.stop, self.child, self.proc = argv, stop, name, None
        def start(self):
            started.append(self.argv)
        def join(self, timeout):
            assert self.stop.is_set()
    monkeypatch.setattr(tasks, "Supervisor", Child)
    monkeypatch.setattr(collector, "start_logs", lambda stop: None)
    monkeypatch.setattr(collector, "start_backups", lambda stop: None)
    runtime = daemon.Runtime(tmp_path/"api.sock")
    try:
        assert runtime.start(), runtime.error
        assert any("--daemon-child" in argv for argv in started)
        assert any(argv[-1] == "session" for argv in started)
        assert len(started) == 3 and any(argv[-1] == "tools" for argv in started)
        assert runtime.api.thread.is_alive() and runtime.bus.thread.is_alive()
    finally:
        runtime.close()
    assert runtime.stop.is_set() and not runtime.api.path.exists()


@pytest.mark.slow
def test_daemon_owns_shell_after_reader_disappears(tmp_path, monkeypatch, settings):
    settings(**{"session.enabled":False, "tasks.enabled":False, "knowledge.enabled":False})
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setattr(tasks.Supervisor, "start", lambda self: None)
    monkeypatch.setattr(tasks.Supervisor, "join", lambda *args: None)
    monkeypatch.setattr(collector, "start_logs", lambda stop: None)
    monkeypatch.setattr(collector, "start_backups", lambda stop: None)
    runtime = daemon.Runtime(tmp_path/"api.sock")
    try:
        assert runtime.start(), runtime.error
        name = runtime.open_shell(["/bin/sh", "-i"], tmp_path, dict(os.environ))
        shell = runtime.shells[name]
        shell.write(b"M6=kept; printf 'ready:%s\\n' \"$$\"\n")
        assert until(lambda: f"ready:{shell.pid}".encode() in shell.read(0)["data"])
        cursor = shell.read(0)["end"]
        # Dropping every client reference has no bearing on the Runtime's ownership.
        del shell
        runtime.shells[name].write(b"printf 'reconnected:%s:%s\\n' \"$$\" \"$M6\"\n")
        shell = runtime.shells[name]
        assert until(lambda: f"reconnected:{shell.pid}:kept".encode() in shell.read(cursor)["data"])
    finally:
        runtime.close()
    assert shell.status is not None and not shell.thread.is_alive()


@pytest.mark.slow
def test_owner_disconnect_reconnect_uses_same_daemon_shell(tmp_path, monkeypatch, settings):
    settings(session__enabled=False, tasks__enabled=False, knowledge__enabled=False)
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setattr(tasks.Supervisor, "start", lambda self: None)
    monkeypatch.setattr(tasks.Supervisor, "join", lambda *args: None)
    monkeypatch.setattr(collector, "start_logs", lambda stop: None)
    monkeypatch.setattr(collector, "start_backups", lambda stop: None)
    runtime = daemon.Runtime(tmp_path/"api.sock")
    try:
        assert runtime.start(), runtime.error
        with api.Client(runtime.api.path, owner=True) as first:
            opened = first.request("pty.open", {"slot":"test", "argv":["/bin/sh", "-i"], "cwd":str(tmp_path)})
            first.request("pty.write", {"id":opened["id"], "data":base64.b64encode(b"M6=kept; cd /; printf 'started:%s\\n' \"$$\"; read LINE; printf 'done:%s:%s:%s\\n' \"$$\" \"$M6\" \"$PWD\"\n").decode()})
            shell = runtime.shells[opened["id"]]
            assert until(lambda: f"started:{shell.pid}".encode() in shell.read(0)["data"])
        assert shell.status is None
        with api.Client(runtime.api.path, owner=True) as second:
            again = second.request("pty.open", {"slot":"test"})
            assert again["id"] == opened["id"] and again["pid"] == opened["pid"]
            second.request("pty.write", {"id":again["id"], "data":base64.b64encode(b"continue\n").decode()})
            assert until(lambda: f"done:{shell.pid}:kept:/".encode() in shell.read(0)["data"])
            got = second.request("pty.read", {"id":again["id"], "after":0})
            assert b"kept:/" in base64.b64decode(got["data"])
    finally:
        runtime.close()


@pytest.mark.slow
@pytest.mark.serial
@pytest.mark.real_tools("zsh")
def test_real_lazy_client_detaches_and_reopens_same_shell(tmp_path, monkeypatch, settings, tool_sandbox):
    import pty, select, subprocess, sys, re
    from lucytop.core import config
    from conftest import BASE
    monkeypatch.setenv("PATH", str(tool_sandbox)+os.pathsep+str(BASE))
    monkeypatch.setenv("LUCYTOP_SOCKET", "lt-m6-no-tmux")
    settings(session__enabled=False, tasks__enabled=False, knowledge__enabled=False)
    monkeypatch.setattr(tasks.Supervisor, "start", lambda self: None)
    monkeypatch.setattr(tasks.Supervisor, "join", lambda *args: None)
    monkeypatch.setattr(collector, "start_logs", lambda stop: None)
    monkeypatch.setattr(collector, "start_backups", lambda stop: None)
    home = tmp_path/"owner-home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("ZDOTDIR", raising=False)
    (home/".zshrc").write_text("unset HISTFILE\n")
    runtime = daemon.Runtime()
    clients = []
    def start(argv=None):
        master, slave = pty.openpty()
        import fcntl, termios, struct
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 0, 0))
        env = dict(os.environ)
        env["TERM"] = "xterm-256color"
        for key in ("LUCY_DAEMON_TERMINAL", "TMUX", "TMUX_PANE", "LUCY_PANE"):
            env.pop(key, None)
        command = argv or [sys.executable, str(config.ROOT/"lazy"), "--no-tmux"]
        process = subprocess.Popen([sys.executable, str(config.ROOT/"src/lucytop/plane/pty.py"), *command], env=env,
                                   stdin=slave, stdout=slave, stderr=slave)
        os.close(slave)
        clients.append((process, master))
        return process, master
    def hear(fd, pattern):
        captured = bytearray()
        def received():
            if select.select([fd], [], [], .05)[0]:
                try:
                    captured.extend(os.read(fd, 65536))
                except OSError:
                    pass
            return re.search(pattern, captured)
        assert until(received), bytes(captured[-2000:])
        return re.search(pattern, captured)
    try:
        assert runtime.start(), runtime.error
        first, fd = start()
        hear(fd, rb"\x1b\[\?2004h")
        os.write(fd, b"REMOTE_MARK=kept; printf 'M6REMOTE:%s:%s\\n' \"$$\" \"$REMOTE_MARK\"\n")
        pid = hear(fd, rb"M6REMOTE:([0-9]+):kept").group(1)
        os.write(fd, b"\x1d")
        assert first.wait(10) == 0
        second, fd2 = start()
        hear(fd2, rb"\x1b\[\?2004h")
        os.write(fd2, b"printf 'M6AGAIN:%s:%s\\n' \"$$\" \"$REMOTE_MARK\"\n")
        assert hear(fd2, rb"M6AGAIN:([0-9]+):kept").group(1) == pid
        import shlex, time
        sentinel = tmp_path/"draft-ran"
        with api.Client(owner=True) as owner:
            drafted = owner.request("pty.draft", {"command":"touch "+shlex.quote(str(sentinel))})
            assert drafted["drafted"] and not sentinel.exists()
        ready = time.monotonic()+.4
        assert until(lambda:time.monotonic() >= ready)
        os.write(fd2, b"\r")
        diagnostic = bytearray()
        def executed():
            if select.select([fd2], [], [], .05)[0]:
                diagnostic.extend(os.read(fd2, 65536))
            return sentinel.exists()
        assert until(executed), bytes(diagnostic[-2500:])
        os.write(fd2, b"\x1d")
        assert second.wait(10) == 0
        overview, fd3 = start([sys.executable, str(config.ROOT/"lucytop.py"), "--overview"])
        hear(fd3, rb"Compute|Machine|Network")
        assert overview.poll() is None
        os.write(fd3, b"q\n")
        def exited():
            if select.select([fd3], [], [], .05)[0]:
                try:
                    os.read(fd3, 65536)
                except OSError:
                    pass
            return overview.poll() is not None
        assert until(exited)
        assert overview.returncode == 0
    finally:
        for process, master in clients:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(3)
            os.close(master)
        runtime.close()
