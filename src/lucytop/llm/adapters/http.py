"""The HTTP adapters: Ollama (POST {base}/api/chat) and OpenAI-compatible servers (POST {base}/chat/completions).
LucyTop sends no tool definitions, so the model can call nothing (notools). No credential is ever sent or stored: a
server that answers 401/403 is unavailable ("needs auth — not supported"). Probes and calls use http.client directly
(no proxy from the environment, the socket stays reachable so a cancel can close it)."""
import http.client
import ipaddress
import json
import threading
import time
import urllib.parse

import lucytop.core.config as lucy_config
from lucytop.llm.adapters import Adapter, tokens

NEEDS_AUTH = "needs auth — not supported"
BASE_CAPS = frozenset({"notools", "json", "stream"})
HEADERS = {"Content-Type": "application/json", "Accept": "application/json"}


def loopback(base):
    host = urllib.parse.urlsplit(base).hostname or ""
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def connection(url, timeout):
    """(HTTPConnection, path) for an http(s) URL; ValueError for any other scheme."""
    parts = urllib.parse.urlsplit(url)
    kind = {"http": http.client.HTTPConnection, "https": http.client.HTTPSConnection}.get(parts.scheme)
    if kind is None or not parts.hostname:
        raise ValueError(f"not an http(s) URL: {url[:80]!r}")
    return kind(parts.hostname, parts.port, timeout=timeout), (parts.path or "/")+(f"?{parts.query}" if parts.query else "")


def fetch(url, timeout, body=None):
    """(status, JSON or None) for one bounded GET (or POST of body); OSError/ValueError when it cannot be had."""
    conn, path = connection(url, timeout)
    try:
        data = None if body is None else json.dumps(body).encode()
        conn.request("GET" if data is None else "POST", path, data, HEADERS)
        resp = conn.getresponse()
        raw = resp.read(4 << 20)
        try:
            return resp.status, json.loads(raw) if raw else None
        except ValueError:
            return resp.status, None
    finally:
        conn.close()


class HTTPAdapter(Adapter):
    http = True
    MODELS = ""   # the probe path under base
    CHAT = ""     # the chat path under base

    def __init__(self, base, name):
        self.base, self.name = base.rstrip("/"), name
        self.caps = BASE_CAPS | ({"local"} if loopback(self.base) else set())
        self.models, self._lock = [], threading.Lock()

    def _probe_seconds(self):
        return float(lucy_config.get("llm.probe_seconds"))

    def _listed(self, data):
        raise NotImplementedError

    def available(self):
        """One bounded GET of the model list; the models found are kept for the default model."""
        try:
            status, data = fetch(self.base+self.MODELS, self._probe_seconds())
        except (OSError, ValueError, http.client.HTTPException) as exc:
            return False, f"no server at {self.base} ({type(exc).__name__})"
        if status in (401, 403):
            return False, NEEDS_AUTH
        if status != 200:
            return False, f"server at {self.base} answered HTTP {status}"
        models = self._listed(data)
        with self._lock:
            self.models = models
        return (True, "") if models else (False, f"server at {self.base} lists no models")

    def model(self, model):
        """The model a call uses: the one named, else the first the server listed."""
        if model:
            return model
        with self._lock:
            if self.models:
                return self.models[0]
        raise ValueError(f"{self.name}: no model named and none listed")

    def request(self, prompt, payload, model):
        body = {"model": self.model(model), "stream": False,
                "messages": [{"role": "system", "content": prompt}, {"role": "user", "content": payload}]}
        return self.base+self.CHAT, json.dumps(body).encode(), dict(HEADERS)


class Ollama(HTTPAdapter):
    MODELS, CHAT, EMBED = "/api/tags", "/api/chat", "/api/embed"

    def __init__(self, base, name="ollama"):
        super().__init__(base, name)
        self._shown = {}   # model -> (monotonic time, has tools)

    def pinned(self, name, digest):
        if not loopback(self.base) or len(digest) != 64:
            return False
        try:
            status, data = fetch(self.base+self.MODELS, self._probe_seconds())
            return status == 200 and isinstance(data, dict) and any(
                isinstance(m, dict) and m.get("name") == name and m.get("digest") == digest for m in data.get("models") or [])
        except (OSError, ValueError, http.client.HTTPException):
            return False

    def _listed(self, data):
        items = data.get("models") if isinstance(data, dict) else None
        return [m["name"] for m in items or [] if isinstance(m, dict) and isinstance(m.get("name"), str)]

    def caps_for(self, model):
        """catalog only when the server's /api/show lists "tools" among the model's capabilities (asked once per
        llm.availability_seconds)."""
        try:
            model = self.model(model)
        except ValueError:
            return self.caps
        now, ttl = time.monotonic(), float(lucy_config.get("llm.availability_seconds"))
        with self._lock:
            hit = self._shown.get(model)
        if hit is None or now-hit[0] >= ttl:
            try:
                status, data = fetch(self.base+"/api/show", self._probe_seconds(), {"model": model})
                caps = data.get("capabilities") if status == 200 and isinstance(data, dict) else None
                hit = (now, isinstance(caps, list) and "tools" in caps)
            except (OSError, ValueError, http.client.HTTPException):
                hit = (now, False)
            with self._lock:
                self._shown[model] = hit
        return self.caps | ({"catalog"} if hit[1] else set())

    def parse(self, body):
        try:
            text = json.loads(body)["message"]["content"]
        except (ValueError, KeyError, TypeError):
            raise ValueError("not an Ollama chat answer") from None
        if not isinstance(text, str):
            raise ValueError("not an Ollama chat answer")
        return text

    def usage(self, body):
        try:
            doc = json.loads(body)
            return tokens(doc.get("prompt_eval_count"), doc.get("eval_count"))
        except (ValueError, AttributeError):
            return None

    def embed(self, texts, model, timeout=None, keep_alive=None, *, digest=None):
        """Vectors for texts from one POST {base}/api/embed (plan 35 T3: the knowledge library's embedder switch).
        Loopback only: another base is refused before any connection (the texts never leave this machine). Bounded:
        `timeout` seconds per socket operation (default llm.probe_seconds). ValueError for a refusal or a malformed
        answer, OSError/HTTPException when the server cannot be reached; never retried here."""
        if not loopback(self.base):
            raise ValueError(f"{self.name}: embeddings only from a loopback server, not {self.base}")
        texts = [str(t) for t in texts]
        if not texts:
            return []
        if digest is not None and not self.pinned(model, digest):
            raise ValueError("Qwen embedding model missing or digest changed")
        body = {"model": str(model), "input": texts}
        if keep_alive is not None:
            body["keep_alive"] = keep_alive
        status, data = fetch(self.base+self.EMBED, float(timeout) if timeout else self._probe_seconds(), body)
        if status in (401, 403):
            raise ValueError(NEEDS_AUTH)
        if status != 200:
            raise ValueError(f"{self.name}: /api/embed answered HTTP {status}")
        rows = data.get("embeddings") if isinstance(data, dict) else None
        if not (isinstance(rows, list) and len(rows) == len(texts) and rows and all(
                isinstance(r, list) and r and len(r) == len(rows[0]) and all(
                    isinstance(x, (int, float)) and not isinstance(x, bool) for x in r) for r in rows)):
            raise ValueError(f"{self.name}: not an embeddings answer")
        return rows


class OpenAICompatible(HTTPAdapter):
    MODELS, CHAT = "/models", "/chat/completions"

    def __init__(self, base, tools, name="openai"):
        super().__init__(base, name)
        self.tools = bool(tools)
        if self.tools:
            self.caps = self.caps | {"catalog"}

    def _listed(self, data):
        items = data.get("data") if isinstance(data, dict) else None
        return [m["id"] for m in items or [] if isinstance(m, dict) and isinstance(m.get("id"), str)]

    def parse(self, body):
        try:
            text = json.loads(body)["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError):
            raise ValueError("not a chat completion") from None
        if not isinstance(text, str):
            raise ValueError("not a chat completion")
        return text

    def usage(self, body):
        try:
            use = json.loads(body).get("usage")
            if not isinstance(use, dict):
                return None
            more = use.get("prompt_tokens_details")
            return tokens(use.get("prompt_tokens"), use.get("completion_tokens"),
                          more.get("cached_tokens") if isinstance(more, dict) else None)
        except (ValueError, AttributeError):
            return None
