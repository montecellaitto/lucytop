"""The model-server adapter contract: one full Ollama adapter and one generic OpenAI-compatible adapter (LM Studio,
llama.cpp, vLLM, any /v1 server) whose capabilities come from the server's own replies, never from its port or name.

    Server = {id, kind, base, version, up, caps: [CAPS in order], pid?, error?, slots?}
    Model  = {name, size, quant, family, ctx, loaded, mem_bytes, device, keep_alive}

Every reply, name and error is masked (lucy_store.mask) before it leaves this module. Every request is one bounded
HTTP call through llm/adapters/http.py (models.probe_timeout for reads, models.action_timeout for acts; a pull is
bounded per read and in total by models.pull_seconds); no credential is ever sent, a 401/403 is "needs auth — not
supported". An adapter never starts or stops a server: START (a security list, in code) is the fixed argv handed to the
owner in Lazy as a command (models/actions.py)."""
import http.client
import json
import time
from typing import Callable, Protocol

import lucytop.core.config as lucy_config
import lucytop.plane.store as lucy_store
from lucytop.llm.adapters.http import NEEDS_AUTH, connection, fetch

CAPS = ("list", "loaded", "load", "unload", "opts", "pull", "remove")
OPTS = ("num_ctx", "num_gpu", "keep_alive")   # the per-request options a load may set (Ollama)
START = {"ollama": ("ollama", "serve"), "lmstudio": ("lms", "server", "start")}   # the only server start argv, per kind
ERRORS = (OSError, ValueError, http.client.HTTPException)


class Unsupported(Exception):
    """The server cannot do this verb (its replies did not show the capability)."""


class ModelServer(Protocol):
    id: str
    kind: str

    def probe(self) -> dict: ...
    def models(self) -> list: ...
    def loaded(self) -> list: ...
    def load(self, name: str, opts: dict) -> str: ...
    def unload(self, name: str) -> str: ...
    def pull(self, name: str, progress: Callable[[float], None], stop) -> str: ...
    def remove(self, name: str) -> str: ...


def _seconds(key):
    return float(lucy_config.get(key))


def _text(value):
    return lucy_store.mask_text(str(value))[0]


def _model(name, **more):
    m = {"name": name, "size": None, "quant": None, "family": None, "ctx": None, "loaded": False, "mem_bytes": None,
         "device": None, "keep_alive": None}
    m.update(more)
    return lucy_store.mask(m)


def _call(method, url, timeout, body=None):
    """(status, JSON or None) for one bounded request of any method (fetch covers GET/POST)."""
    if method in ("GET", "POST"):
        return fetch(url, timeout, body)
    conn, path = connection(url, timeout)
    try:
        conn.request(method, path, None if body is None else json.dumps(body).encode(), {"Content-Type": "application/json"})
        resp = conn.getresponse()
        raw = resp.read(1 << 20)
        try:
            return resp.status, json.loads(raw) if raw else None
        except ValueError:
            return resp.status, None
    finally:
        conn.close()


def _failed(status, data, what):
    why = data.get("error") if isinstance(data, dict) else None
    return RuntimeError(_text(f"{what}: {why or f'HTTP {status}'}"))


def check_opts(opts):
    """The per-request options, validated: only OPTS; num_ctx 1..models.max_ctx, num_gpu >= 0; keep_alive text or a
    whole number of seconds. ValueError."""
    opts = dict(opts or {})
    bad = sorted(set(opts)-set(OPTS))
    if bad:
        raise ValueError(f"unknown option {', '.join(bad)} (options: {', '.join(OPTS)})")
    for key in ("num_ctx", "num_gpu"):
        if key in opts:
            v = opts[key]
            if isinstance(v, bool) or not isinstance(v, int) or v < (1 if key == "num_ctx" else 0):
                raise ValueError(f"option {key} must be a whole number")
    if "num_ctx" in opts and opts["num_ctx"] > int(lucy_config.get("models.max_ctx")):
        raise ValueError(f"option num_ctx is over models.max_ctx ({lucy_config.get('models.max_ctx')})")
    if "keep_alive" in opts and (isinstance(opts["keep_alive"], bool) or not isinstance(opts["keep_alive"], (str, int))
                                 or len(str(opts["keep_alive"])) > 16):
        raise ValueError("option keep_alive must be text like 10m or a number of seconds")
    return opts


class _Base:
    kind = ""

    def __init__(self, base, id):
        self.base, self.id = base.rstrip("/"), id
        self.caps = None     # unknown until probe(); then the set its replies showed
        self.server = None   # the last probe()

    def _server(self, **more):
        s = {"id": self.id, "kind": self.kind, "base": self.base, "version": None, "up": False, "caps": []}
        s.update(more)
        return s

    def _down(self, exc):
        self.caps = set()
        return self._done(self._server(error=f"no server at {self.base} ({type(exc).__name__})"))

    def _done(self, s):
        s["caps"] = [c for c in CAPS if c in (self.caps or ())]
        self.server = lucy_store.mask(s)
        return self.server

    def _need(self, cap):
        if self.caps is None:
            self.probe()
        if cap not in self.caps:
            raise Unsupported(_text(f"{cap} not supported by {self.id}"))

    def load(self, name, opts):
        self._need("load")
        raise Unsupported(_text(f"load not supported by {self.id}"))

    def unload(self, name):
        self._need("unload")
        raise Unsupported(_text(f"unload not supported by {self.id}"))

    def pull(self, name, progress, stop):
        self._need("pull")
        raise Unsupported(_text(f"pull not supported by {self.id}"))

    def remove(self, name):
        self._need("remove")
        raise Unsupported(_text(f"remove not supported by {self.id}"))


class Ollama(_Base):
    """Ollama: every capability, once /api/tags answers like Ollama."""
    kind = "ollama"

    def __init__(self, base, id="ollama"):
        super().__init__(base, id)
        self._ctx = {}   # (name, digest) -> context length from /api/show

    def _get(self, path, body=None, timeout=None):
        return fetch(self.base+path, _seconds("models.probe_timeout") if timeout is None else timeout, body)

    def probe(self):
        try:
            status, data = self._get("/api/tags")
        except ERRORS as exc:
            return self._down(exc)
        if status in (401, 403):
            self.caps = set()
            return self._done(self._server(error=NEEDS_AUTH))
        if status != 200 or not isinstance(data, dict) or not isinstance(data.get("models"), list):
            self.caps = set()
            return self._done(self._server(up=True, error=f"not an ollama server (HTTP {status})"))
        self.caps, version = set(CAPS), None
        try:
            status, data = self._get("/api/version")
            version = data.get("version") if status == 200 and isinstance(data, dict) else None
        except ERRORS:
            pass
        return self._done(self._server(up=True, version=version if isinstance(version, str) else None))

    def _show_ctx(self, name, digest):
        key = (name, digest)
        if key not in self._ctx:
            try:
                status, data = self._get("/api/show", {"model": name})
                info = data.get("model_info") if status == 200 and isinstance(data, dict) else None
                ctx = next((v for k, v in (info or {}).items() if k.endswith(".context_length") and isinstance(v, int)), None)
            except ERRORS:
                return None
            self._ctx[key] = ctx
        return self._ctx[key]

    def _ps(self):
        status, data = self._get("/api/ps")
        if status != 200 or not isinstance(data, dict):
            raise _failed(status, data, f"{self.id} /api/ps")
        out = []
        for m in data.get("models") or []:
            if not isinstance(m, dict) or not isinstance(m.get("name"), str):
                continue
            size, vram = m.get("size") or 0, m.get("size_vram") or 0
            device = "gpu" if size and vram >= size else "cpu" if not vram else f"gpu {100*vram//size}%"
            details = m.get("details") or {}
            out.append(_model(m["name"], size=size or None, quant=details.get("quantization_level"), family=details.get("family"),
                              ctx=m.get("context_length"), loaded=True, mem_bytes=size or None, device=device,
                              keep_alive=m.get("expires_at")))
        return out

    def models(self):
        self._need("list")
        status, data = self._get("/api/tags")
        if status != 200 or not isinstance(data, dict):
            raise _failed(status, data, f"{self.id} /api/tags")
        loaded = {m["name"]: m for m in self._ps()}
        out = []
        for m in data.get("models") or []:
            if not isinstance(m, dict) or not isinstance(m.get("name"), str):
                continue
            name, details = m["name"], m.get("details") or {}
            hot = loaded.get(lucy_store.mask(name))
            out.append(_model(name, size=m.get("size"), quant=details.get("quantization_level"), family=details.get("family"),
                              ctx=(hot or {}).get("ctx") or self._show_ctx(name, m.get("digest")), loaded=hot is not None,
                              mem_bytes=(hot or {}).get("mem_bytes"), device=(hot or {}).get("device"),
                              keep_alive=(hot or {}).get("keep_alive")))
        return out

    def loaded(self):
        self._need("loaded")
        return self._ps()

    def _generate(self, name, body, verb):
        status, data = fetch(self.base+"/api/generate", _seconds("models.action_timeout"), {"model": name, "stream": False, **body})
        if status != 200:
            raise _failed(status, data, f"{verb} {name}")
        return _text(f"{verb}ed {name} on {self.id}")

    def load(self, name, opts):
        self._need("load")
        opts = check_opts(opts)
        body = {k: v for k, v in (("keep_alive", opts.get("keep_alive")),) if v is not None}
        options = {k: opts[k] for k in ("num_ctx", "num_gpu") if k in opts}
        return self._generate(name, {**body, **({"options": options} if options else {})}, "load")

    def unload(self, name):
        self._need("unload")
        return self._generate(name, {"keep_alive": 0}, "unload")

    def pull(self, name, progress, stop):
        """Stream /api/pull: progress(fraction) per downloading line; "stopped" when stop is set (the stream is closed);
        RuntimeError on an error line, a bad answer or past models.pull_seconds."""
        self._need("pull")
        conn, path = connection(self.base+"/api/pull", _seconds("models.action_timeout"))
        end = time.monotonic()+_seconds("models.pull_seconds")
        try:
            conn.request("POST", path, json.dumps({"model": name, "stream": True}).encode(), {"Content-Type": "application/json"})
            resp = conn.getresponse()
            if resp.status != 200:
                raw = resp.read(65536)
                try:
                    data = json.loads(raw)
                except ValueError:
                    data = None
                raise _failed(resp.status, data, f"pull {name}")
            while not stop.is_set():
                if time.monotonic() > end:
                    raise RuntimeError(_text(f"pull {name}: over models.pull_seconds"))
                line = resp.readline(65536)
                if not line:
                    raise RuntimeError(_text(f"pull {name}: the server ended the stream"))
                try:
                    data = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(data, dict):
                    continue
                if data.get("error"):
                    raise RuntimeError(_text(f"pull {name}: {data['error']}"))
                if data.get("status") == "success":
                    return _text(f"pulled {name} on {self.id}")
                total, done = data.get("total"), data.get("completed")
                if isinstance(total, int) and total > 0 and isinstance(done, int):
                    progress(min(1.0, done/total))
            return "stopped"
        except ERRORS as exc:
            raise RuntimeError(_text(f"pull {name}: {type(exc).__name__}: {exc}")) from None
        finally:
            conn.close()

    def remove(self, name):
        self._need("remove")
        status, data = _call("DELETE", self.base+"/api/delete", _seconds("models.action_timeout"), {"model": name})
        if status != 200:
            raise _failed(status, data, f"remove {name}")
        return _text(f"removed {name} from {self.id}")


class OpenAICompat(_Base):
    """Any OpenAI-compatible server: it lists models (/models under its base). llama.cpp is known by its /props reply
    (context size, slots; its one model is loaded), LM Studio by /api/v0/models (each model's loaded state). Nothing
    else is assumed: load, unload, pull and remove are not supported here."""
    kind = "openai"

    def __init__(self, base, id="openai"):
        super().__init__(base, id)
        self.root = self.base[:-3] if self.base.endswith("/v1") else self.base
        self.props, self.lms = None, None

    def _get(self, url):
        return fetch(url, _seconds("models.probe_timeout"))

    def probe(self):
        self.kind = "openai"
        try:
            status, data = self._get(self.base+"/models")
        except ERRORS as exc:
            return self._down(exc)
        if status in (401, 403):
            self.caps = set()
            return self._done(self._server(error=NEEDS_AUTH))
        if status != 200 or not isinstance(data, dict) or not isinstance(data.get("data"), list):
            self.caps = set()
            return self._done(self._server(up=True, error=f"no model list (HTTP {status})"))
        self.caps, more = {"list"}, {}
        props = self._json(self.root+"/props")
        if isinstance(props, dict) and ("default_generation_settings" in props or "total_slots" in props):
            self.kind, self.props, self.lms = "llamacpp", props, None
            self.caps.add("loaded")
            slots = self._json(self.root+"/slots")
            more["slots"] = {"total": props.get("total_slots"),
                             "busy": sum(1 for s in slots if isinstance(s, dict) and s.get("is_processing"))
                             if isinstance(slots, list) else None}
            more["version"] = props.get("build_info") if isinstance(props.get("build_info"), str) else None
        else:
            lms = self._json(self.root+"/api/v0/models")
            items = lms.get("data") if isinstance(lms, dict) else None
            if isinstance(items, list) and any(isinstance(m, dict) and "state" in m for m in items):
                self.kind, self.lms, self.props = "lmstudio", {m["id"]: m for m in items if isinstance(m, dict) and isinstance(m.get("id"), str)}, None
                self.caps.add("loaded")
        return self._done(self._server(up=True, **more))

    def _json(self, url):
        try:
            status, data = self._get(url)
        except ERRORS:
            return None
        return data if status == 200 else None

    def models(self):
        self._need("list")
        status, data = self._get(self.base+"/models")
        if status != 200 or not isinstance(data, dict):
            raise _failed(status, data, f"{self.id} /models")
        if self.kind == "lmstudio":
            lms = self._json(self.root+"/api/v0/models")
            self.lms = {m["id"]: m for m in (lms or {}).get("data") or [] if isinstance(m, dict) and isinstance(m.get("id"), str)}
        ctx = ((self.props or {}).get("default_generation_settings") or {}).get("n_ctx")
        out = []
        for m in data.get("data") or []:
            if not isinstance(m, dict) or not isinstance(m.get("id"), str):
                continue
            if self.kind == "llamacpp":
                out.append(_model(m["id"], ctx=ctx, loaded=True))
            elif self.kind == "lmstudio":
                info = (self.lms or {}).get(m["id"]) or {}
                out.append(_model(m["id"], quant=info.get("quantization"), family=info.get("arch"),
                                  ctx=info.get("max_context_length"), loaded=info.get("state") == "loaded"))
            else:
                out.append(_model(m["id"]))
        return out

    def loaded(self):
        self._need("loaded")
        return [m for m in self.models() if m["loaded"]]


def adapter(entry) -> ModelServer:
    """The adapter for a registry entry (config/data/llm_providers.yaml): api ollama -> Ollama, api openai -> OpenAICompat.
    ValueError for a provider that is not an HTTP model server."""
    if entry.get("kind", "http") != "http" or entry.get("api") not in ("ollama", "openai") or not isinstance(entry.get("base"), str):
        raise ValueError(f"{entry.get('id')!r} is not an HTTP model server")
    return (Ollama if entry["api"] == "ollama" else OpenAICompat)(entry["base"], entry["id"])


def identify(entry) -> ModelServer:
    """The adapter for whatever answers at an entry's base, from its replies (probed once; .server holds the answer):
    Ollama when /api/tags answers like Ollama, else OpenAI-compatible when a model list answers, else (nothing usable)
    the entry's own adapter with its down or unusable probe. api may be None (a port found by discovery)."""
    base = entry["base"].rstrip("/")
    root = base[:-3] if base.endswith("/v1") else base
    o = Ollama(root, entry["id"])
    s = o.probe()
    if s["up"] and s["caps"]:
        return o
    c = OpenAICompat(base if entry.get("api") == "openai" else root+"/v1", entry["id"])
    t = c.probe()
    if t["up"] and t["caps"]:
        return c
    return c if entry.get("api") == "openai" else o
