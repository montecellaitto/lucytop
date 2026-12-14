"""A fake model server on 127.0.0.1:0 for the HTTP adapters and the model-server adapters (models/servers.py): Ollama
(/api/tags, /api/show, /api/chat, /api/version, /api/ps, /api/generate (load/unload by keep_alive), /api/pull (streamed),
/api/delete), OpenAI-compatible (/v1/models, /v1/chat/completions), llama.cpp (/props, /slots) and LM Studio
(/api/v0/models). Never a real network: it binds loopback only and records every request (method, path, headers, JSON
body) in .seen. Behaviour knobs: auth (every route answers 401), hang (chat waits up to that many seconds, or until
close()), probe_hang (the same for the model list, /api/version and /api/show), tools (models whose /api/show lists the
tools capability), reply (the answer), ollama (False: no /api/* routes, an openai-only server), props (a dict: llama.cpp's
/props reply; None: 404), slots (llama.cpp's /slots reply), lmstudio (a dict model -> "loaded"/"not-loaded": LM Studio's
/api/v0/models; None: 404), sizes, quants, ctx, loaded (Ollama's loaded models: name -> bytes held, all in VRAM), version,
pull_lines (the NDJSON lines /api/pull streams), pull_gap (seconds between them, or until close()), embed_dim and
embed_hang (/api/embed: the vectors' size; seconds to wait first, or until close())."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

GB = 1 << 30


class FakeServer:
    def __init__(self):
        self.models, self.tools, self.reply, self.auth, self.hang = ["llama3", "qwen3"], {"qwen3"}, "OK", False, 0
        self.probe_hang = 0
        self.ollama, self.props, self.slots, self.lmstudio, self.version = True, None, None, None, "0.5.1"
        self.sizes, self.quants, self.ctx = {"llama3": 4*GB, "qwen3": 5*GB}, {"llama3": "Q4_K_M", "qwen3": "Q4_0"}, {"llama3": 8192, "qwen3": 40960}
        self.loaded, self.pull_lines, self.pull_gap = {}, [], 0
        self.embed_dim, self.embed_hang = 8, 0   # /api/embed: vectors of this many numbers; hang: wait that long first
        self.seen, self._quit = [], threading.Event()
        server = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"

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

            def _stream(self, lines):
                try:
                    self.send_response(200)
                    self.send_header("Content-Type", "application/x-ndjson")
                    self.end_headers()
                    for line in lines:
                        self.wfile.write((json.dumps(line)+"\n").encode())
                        self.wfile.flush()
                        if server.pull_gap and server._quit.wait(server.pull_gap):
                            return
                except OSError:
                    pass

            def _tag(self, m):
                return {"name": m, "model": m, "size": server.sizes.get(m, GB), "digest": "d"+m,
                        "details": {"family": "llama", "parameter_size": "8B", "quantization_level": server.quants.get(m, "Q4_0")}}

            def _answer(self, body):
                server.seen.append({"method": self.command, "path": self.path, "headers": dict(self.headers), "body": body})
                if server.auth:
                    return self._send(401, {"error": "unauthorized"})
                path = self.path
                if server.probe_hang and path in ("/api/tags", "/v1/models", "/api/show", "/api/version"):
                    server._quit.wait(server.probe_hang)
                if path == "/v1/models":
                    return self._send(200, {"object": "list", "data": [{"id": m} for m in server.models]})
                if path == "/props" and server.props is not None:
                    return self._send(200, server.props)
                if path == "/slots" and server.slots is not None:
                    return self._send(200, server.slots)
                if path == "/api/v0/models" and server.lmstudio is not None:
                    return self._send(200, {"data": [{"id": m, "state": s, "quantization": server.quants.get(m), "arch": "llama",
                                                      "max_context_length": server.ctx.get(m)} for m, s in server.lmstudio.items()]})
                if path == "/v1/chat/completions":
                    if server.hang:
                        server._quit.wait(server.hang)
                    return self._send(200, {"choices": [{"index": 0, "message": {"role": "assistant", "content": server.reply}}],
                                      "usage": {"prompt_tokens": 13, "completion_tokens": 5, "prompt_tokens_details": {"cached_tokens": 4}}})
                if not server.ollama or not path.startswith("/api/"):
                    return self._send(404, {"error": "not found"})
                model = (body or {}).get("model")
                if path == "/api/version":
                    return self._send(200, {"version": server.version})
                if path == "/api/tags":
                    return self._send(200, {"models": [self._tag(m) for m in server.models]})
                if path == "/api/ps":
                    return self._send(200, {"models": [{**self._tag(m), "size": vram, "size_vram": vram,
                                                        "expires_at": "2026-12-14T10:05:00Z", "context_length": server.ctx.get(m)}
                                                       for m, vram in server.loaded.items()]})
                if path == "/api/show":
                    if model not in server.models:
                        return self._send(404, {"error": f"model '{model}' not found"})
                    caps = ["completion"]+(["tools"] if model in server.tools else [])
                    return self._send(200, {"capabilities": caps, "details": self._tag(model)["details"],
                                            "model_info": {"general.architecture": "llama", "llama.context_length": server.ctx.get(model)}})
                if path == "/api/generate":
                    if model not in server.models:
                        return self._send(404, {"error": f"model '{model}' not found"})
                    if body.get("keep_alive") in (0, "0", "0s"):
                        server.loaded.pop(model, None)
                        return self._send(200, {"model": model, "done": True, "done_reason": "unload"})
                    server.loaded[model] = server.sizes.get(model, GB)
                    return self._send(200, {"model": model, "done": True, "done_reason": "load"})
                if path == "/api/pull":
                    return self._stream(server.pull_lines)
                if path == "/api/delete":
                    if model not in server.models:
                        return self._send(404, {"error": f"model '{model}' not found"})
                    server.models.remove(model)
                    return self._send(200, {})
                if path == "/api/embed":
                    if server.embed_hang:
                        server._quit.wait(server.embed_hang)
                    texts = body.get("input") if isinstance(body, dict) else None
                    texts = [texts] if isinstance(texts, str) else texts or []
                    return self._send(200, {"model": model, "embeddings": [server.vector(t) for t in texts]})
                if path == "/api/chat":
                    if server.hang:
                        server._quit.wait(server.hang)
                    return self._send(200, {"model": body["model"], "message": {"role": "assistant", "content": server.reply}, "done": True,
                                             "prompt_eval_count": 11, "eval_count": 7})
                return self._send(404, {"error": "not found"})

            def _body(self):
                size = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(size) if size else b""
                return json.loads(raw) if raw else None

            def do_GET(self):
                self._answer(None)

            def do_POST(self):
                self._answer(self._body())

            def do_DELETE(self):
                self._answer(self._body())

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}"
        self._thread = threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": .05}, daemon=True)
        self._thread.start()

    def vector(self, text):
        """A deterministic embedding of text (embed_dim numbers from its sha256; texts sharing words are close)."""
        import hashlib
        vec = [0.0]*self.embed_dim
        for word in str(text).lower().split() or [str(text)]:
            d = hashlib.sha256(word.encode()).digest()
            vec[d[0] % self.embed_dim] += 1.0 if d[1] & 1 else -1.0
        return vec if any(vec) else [1.0]+[0.0]*(self.embed_dim-1)

    def embeds(self):
        return [s for s in self.seen if s["path"] == "/api/embed"]

    def chats(self):
        return [s for s in self.seen if s["path"] in ("/api/chat", "/v1/chat/completions")]

    def paths(self, method=None):
        return [s["path"] for s in self.seen if method is None or s["method"] == method]

    def close(self):
        self._quit.set()
        self.httpd.shutdown()
        self.httpd.server_close()
