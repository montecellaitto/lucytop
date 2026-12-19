import os
import fcntl
import struct
import termios

import pytest

from lucytop.plane import pty
from tests.helpers import until


@pytest.mark.slow
def test_shell_and_output_survive_disconnect_without_tmux(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.delenv("TMUX", raising=False)
    with pty.Session(["/bin/sh", "-i"], tmp_path, dict(os.environ), rows=24, cols=80) as shell:
        pid = shell.pid
        shell.write(b"M6_KEEP=retained; cd /; printf 'before:%s:%s\\n' \"$$\" \"$M6_KEEP\"\n")
        assert until(lambda: f"before:{pid}:retained".encode() in shell.read(0)["data"])
        cursor = shell.read(0)["end"]
        # No attached reader while the command completes; the daemon still drains the master.
        shell.write(b"printf 'after:%s:%s:%s\\n' \"$$\" \"$M6_KEEP\" \"$PWD\"\n")
        assert until(lambda: f"after:{pid}:retained:/".encode() in shell.read(cursor)["data"])
        assert shell.pid == pid and shell.status is None
        shell.resize(31, 101)
        assert struct.unpack("HHHH", fcntl.ioctl(shell.master, termios.TIOCGWINSZ, b"\0"*8))[:2] == (31, 101)
        shell.write(b"exit 7\n")
        assert until(lambda: shell.status == 7)
    assert shell.thread is None or not shell.thread.is_alive()


@pytest.mark.slow
def test_command_waits_for_input_while_reader_is_disconnected(tmp_path):
    with pty.Session(["/bin/sh", "-i"], tmp_path, dict(os.environ)) as shell:
        shell.write(b"printf 'waiting:%s\\n' \"$$\"; read M6_INPUT; printf 'finished:%s:%s\\n' \"$$\" \"$M6_INPUT\"\n")
        assert until(lambda: f"waiting:{shell.pid}".encode() in shell.read(0)["data"])
        cursor = shell.read(0)["end"]
        assert shell.status is None
        # Reconnecting supplies input to the command already running in the same shell.
        shell.write(b"resumed\n")
        assert until(lambda: f"finished:{shell.pid}:resumed".encode() in shell.read(cursor)["data"])


def test_reconnect_buffer_reports_gap():
    output = pty.Output(8)
    output.append(b"abcdef")
    output.append(b"ghijkl")
    assert output.read(0) == {"start":4, "end":12, "gap":True, "data":b"efghijkl"}
    assert output.read(8) == {"start":8, "end":12, "gap":False, "data":b"ijkl"}
    with pytest.raises(ValueError):
        output.read(13)
    with pytest.raises(ValueError):
        output.read(-1)


@pytest.mark.parametrize("rows,cols", [(0,80), (24,0), (True,80), (24,65536)])
def test_invalid_dimensions_never_spawn(rows, cols, tmp_path):
    with pytest.raises(ValueError):
        pty.Session(["/bin/sh"], tmp_path, {}, rows=rows, cols=cols)
