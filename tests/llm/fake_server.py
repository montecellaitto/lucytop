"""A fake model server on 127.0.0.1:0 for the HTTP adapters: Ollama (/api/tags, /api/show, /api/chat) and
OpenAI-compatible (/v1/models, /v1/chat/completions). Never a real network: it binds loopback only and records every
request (path, headers, JSON body) in .seen. Behaviour knobs: auth (every route answers 401), hang (chat waits up to
that many seconds, or until close()), probe_hang (the same for the model list and /api/show), tools (models whose /api/show lists the tools capability), reply (the answer)."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class FakeServer:
    def __init__(self):
        self.models, self.tools, self.reply, self.auth, self.hang = ["llama3", "qwen3"], {"qwen3"}, "OK", False, 0
        self.probe_hang = 0
        self.seen, self._quit = [], threading.Event()
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, obj):
                body = json.dumps(obj).encode()
                try:
                    self.send_response(code)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                except OSError:
                    pass

            def _answer(self, body):
                server.seen.append({"method": self.command, "path": self.path, "headers": dict(self.headers), "body": body})
                if server.auth:
                    return self._send(401, {"error": "unauthorized"})
                path = self.path
                if server.probe_hang and path in ("/api/tags", "/v1/models", "/api/show"):
                    server._quit.wait(server.probe_hang)
                if path == "/api/tags":
                    return self._send(200, {"models": [{"name": m} for m in server.models]})
                if path == "/v1/models":
                    return self._send(200, {"object": "list", "data": [{"id": m} for m in server.models]})
                if path == "/api/show":
                    caps = ["completion"]+(["tools"] if (body or {}).get("model") in server.tools else [])
                    return self._send(200, {"capabilities": caps})
                if path in ("/api/chat", "/v1/chat/completions"):
                    if server.hang:
                        server._quit.wait(server.hang)
                    if path == "/api/chat":
                        return self._send(200, {"model": body["model"], "message": {"role": "assistant", "content": server.reply}, "done": True,
                                                 "prompt_eval_count": 11, "eval_count": 7})
                    return self._send(200, {"choices": [{"index": 0, "message": {"role": "assistant", "content": server.reply}}],
                                      "usage": {"prompt_tokens": 13, "completion_tokens": 5, "prompt_tokens_details": {"cached_tokens": 4}}})
                return self._send(404, {"error": "not found"})

            def do_GET(self):
                self._answer(None)

            def do_POST(self):
                size = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(size) if size else b""
                self._answer(json.loads(raw) if raw else None)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}"
        self._thread = threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": .05}, daemon=True)
        self._thread.start()

    def chats(self):
        return [s for s in self.seen if s["path"] in ("/api/chat", "/v1/chat/completions")]

    def close(self):
        self._quit.set()
        self.httpd.shutdown()
        self.httpd.server_close()
