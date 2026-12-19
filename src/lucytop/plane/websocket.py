"""Optional desktop transport. It forwards frames to the Unix gateway, which owns every permission check."""
import json
import socket
import threading

from lucytop.core import config
from lucytop.plane import api

ORIGINS = ("tauri://localhost", "http://tauri.localhost")


class Server:
    def __init__(self, path, port=None):
        self.path, self.port = path, int(config.get("daemon.websocket.port") if port is None else port)
        self.server = self.thread = None
        self.lock, self.clients = threading.Lock(), set()

    def start(self):
        from websockets.sync.server import serve
        self.server = serve(self.handle, "127.0.0.1", self.port, origins=ORIGINS, compression=None,
                            max_size=api.FRAME_MAX, max_queue=16, open_timeout=2, close_timeout=1)
        self.port = self.server.socket.getsockname()[1]
        self.thread = threading.Thread(target=self.server.serve_forever, name="lucyd-websocket", daemon=True)
        self.thread.start()

    def handle(self, client):
        from websockets.exceptions import ConnectionClosed
        upstream = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        reader = None
        with self.lock:
            self.clients.add(client)
        try:
            upstream.settimeout(float(config.get("daemon.connect_seconds")))
            upstream.connect(str(self.path))
            upstream.settimeout(None)
            def replies():
                try:
                    with upstream.makefile("rb") as source:
                        while raw := source.readline(api.FRAME_MAX+1):
                            if len(raw) > api.FRAME_MAX:
                                break
                            client.send(raw.decode("utf-8").rstrip("\n"))
                except (OSError, ValueError, ConnectionClosed):
                    pass
                finally:
                    client.close()
            reader = threading.Thread(target=replies, name="lucyd-websocket-replies", daemon=True)
            reader.start()
            first = True
            for raw in client:
                if not isinstance(raw, str):
                    raise ValueError("JSON text frames required")
                frame = json.loads(raw, parse_constant=api._constant)
                if not isinstance(frame, dict):
                    raise ValueError("JSON object required")
                if first and (frame.get("type") != "connect" or "owner_key" not in frame):
                    client.close(1008, "desktop connection capability required")
                    break
                first = False
                upstream.sendall(api._line(frame))
        except (OSError, ValueError, RecursionError, ConnectionClosed):
            pass
        finally:
            client.close()
            try:
                upstream.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            upstream.close()
            if reader is not None:
                reader.join(3)
            with self.lock:
                self.clients.discard(client)

    def stop(self):
        with self.lock:
            clients = list(self.clients)
        for client in clients:
            client.close()
        if self.server is not None:
            self.server.shutdown()
            self.server = None
        if self.thread is not None:
            self.thread.join(3)
            self.thread = None
