"""A daemon-owned shell and bounded output; attaching clients never own its lifetime."""
import os
import sys

if __name__ == "__main__":
    os.login_tty(0)
    os.execvpe(sys.argv[1], sys.argv[1:], os.environ)

import errno
import fcntl
import pty
import select
import signal
import struct
import subprocess
import termios
import threading
import time


class Output:
    def __init__(self, limit):
        if type(limit) is not int or limit <= 0:
            raise ValueError("output bound must be positive")
        self.limit, self.end, self.data = limit, 0, b""
        self.lock = threading.Lock()

    def append(self, data):
        with self.lock:
            self.end += len(data)
            self.data = (self.data+data)[-self.limit:]

    def read(self, after):
        with self.lock:
            if type(after) is not int or not 0 <= after <= self.end:
                raise ValueError("invalid output cursor")
            first = self.end-len(self.data)
            start = max(after, first)
            return {"start":start, "end":self.end, "gap":after < first, "data":self.data[start-first:]}


def _size(rows, cols):
    if any(type(v) is not int or not 1 <= v <= 65535 for v in (rows, cols)):
        raise ValueError("terminal dimensions must be between 1 and 65535")
    return struct.pack("HHHH", rows, cols, 0, 0)


class Session:
    def __init__(self, argv, cwd, env, *, rows=24, cols=80, output_bytes=None):
        size = _size(rows, cols)
        if not isinstance(argv, (list, tuple)) or not argv or not argv[0] or not all(isinstance(arg, str) and "\0" not in arg for arg in argv):
            raise ValueError("shell argv must contain a program and string arguments")
        if output_bytes is None:
            import lucytop.core.config as config
            output_bytes = int(config.get("daemon.pty_output_bytes"))
        self.output, self.size = Output(output_bytes), (rows, cols)
        self.thread = self.proc = None
        self.stopping, self.writing = threading.Event(), threading.Lock()
        self.master, slave = pty.openpty()
        try:
            fcntl.ioctl(slave, termios.TIOCSWINSZ, size)
            # A fresh interpreter acquires the controlling tty; no preexec_fn runs after a multithreaded fork.
            self.proc = subprocess.Popen([sys.executable, __file__, *argv], cwd=cwd, env=env,
                                         stdin=slave, stdout=slave, stderr=slave, close_fds=True)
        except BaseException:
            os.close(self.master)
            raise
        finally:
            os.close(slave)
        self.pid = self.proc.pid
        os.set_blocking(self.master, False)
        self.thread = threading.Thread(target=self._drain, name=f"lucyd-pty-{self.pid}", daemon=True)
        self.thread.start()

    @property
    def status(self):
        return self.proc.poll()

    def _drain(self):
        while not self.stopping.is_set():
            if not select.select([self.master], [], [], .05)[0]:
                continue
            try:
                data = os.read(self.master, 65536)
            except BlockingIOError:
                continue
            except OSError as exc:
                if exc.errno == errno.EIO:
                    return
                raise
            if not data:
                return
            self.output.append(data)

    def read(self, after):
        return self.output.read(after)

    def write(self, data):
        deadline = time.monotonic()+2
        with self.writing:
            while data:
                if time.monotonic() >= deadline:
                    raise TimeoutError("terminal input blocked; input was not retried")
                if self.status is not None or self.stopping.is_set():
                    raise BrokenPipeError("shell has exited")
                if select.select([], [self.master], [], .05)[1]:
                    try:
                        data = data[os.write(self.master, data):]
                    except BlockingIOError:
                        continue

    def resize(self, rows, cols):
        fcntl.ioctl(self.master, termios.TIOCSWINSZ, _size(rows, cols))
        self.size = rows, cols

    def close(self):
        self.stopping.set()
        if self.thread is not None:
            self.thread.join(2)
        if self.master is not None:
            os.close(self.master)   # closing the controlling terminal hangs up its foreground process group
            self.master = None
        if self.proc is not None:
            try:
                self.proc.wait(timeout=1)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(self.pid, signal.SIGKILL)
                except ProcessLookupError:
                    self.proc.kill()
                self.proc.wait(timeout=2)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


