"""The LLM gateway: every stateless LLM call names a profile (config llm.profiles: role, provider, model, fallbacks,
needs, timeout, byte caps). The prompt and payload are masked and size-capped before any provider sees them (over the
cap is refused, never cut); on the Call's own daemon thread the first route whose adapter is available and has every
needed capability is chosen (probes and --version checks happen there) and run, a CLI in its own process group, so
start() and Call.poll() never block. Every finished call is accounted through the
journal queue: one llm_calls row, one journal entry and one llm.call event.

Providers are the registry config/data/llm_providers.yaml (one stable id per entry): claude runs the CLI, api ollama and
api openai entries talk HTTP on the Call's thread, plugin entries are unavailable until their plugin is registered and
listed in llm.plugins (llm/plugins.py); a CLI plugin runs in a private scratch folder under its lockdown and has notools
only after its no-tools canary passed (llm/canary.py). Two
rules stay in code: a call whose source the global pause blocks ends at once as paused, and a fallback never moves to a
metered (or unknown) provider from one that isn't unless that fallback entry says allow_metered: true. The cloud
boundary (plan 42 T3) is a third: a prompt or payload carrying the local-only mark (stacks.fenced: LOCAL_FENCE or
LOCAL_FENCE_ASCII, also \\u-escaped) goes only to a local route (local_route: http on loopback, billing local); every
other route is skipped, fallbacks included, and with none left the call is refused, never sent. A loopback proxy
that forwards off the machine counts as local: the owner's choice, named in config/README."""
import copy
import http.client
import os
import re
import selectors
import shutil
import signal
import socket
import subprocess
import tempfile
import threading
import time
import urllib.parse
from typing import NamedTuple

import lucytop.core.config as lucy_config
import lucytop.plane.journal as lucy_journal
import lucytop.plane.store as lucy_store
import lucytop.llm.adapters.http as lucy_http
import lucytop.llm.plugins as lucy_plugins
from lucytop.llm.adapters import CAPS, Adapter, NotInstalled  # noqa: F401  (re-exported: the gateway's public contract)
from lucytop.llm.adapters.claude import ClaudeCLI
from lucytop.llm.adapters.http import Ollama, OpenAICompatible

import lucytop.plane.pause as lucy_pause
import lucytop.knowledge.stacks as lucy_stacks
import lucytop.storage.message as lucy_message

REGISTRY = "config/data/llm_providers.yaml"
KINDS, APIS = ("cli", "http"), ("ollama", "openai")
BILLING = ("subscription", "local", "metered", "unknown")
METERED = ("metered", "unknown")
# The metered rule (a security list): an API key in the environment makes a provider bill per call.
KEY_VARS = {"claude": ("ANTHROPIC_API_KEY",), "openai": ("OPENAI_API_KEY",)}
ID = re.compile(r"[a-z][a-z0-9_-]{0,31}")
OUTCOMES = ("ok", "failed", "timeout", "cancelled", "refused", "unavailable", "paused")
FIELDS = ("role", "provider", "model", "fallbacks", "needs", "timeout", "max_in_bytes", "max_out_bytes")
# A model name lands in argv after --model: never a leading "-" (checked here too, since model= and env values such as
# LAZY_MODEL bypass the schema).
MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:\[\]-]{0,63}")
ERROR_CHARS = 400
GRANT = re.compile(r"[a-z][a-z0-9_]{0,63}")   # a catalog tool name in a task's grant
TEST_PROMPT = "Reply with the single word OK."
KILL_AFTER = .4   # seconds between SIGTERM and SIGKILL on cancel (Lazy's sequence)
ERR_KEEP = 65536  # stderr bytes kept for the error text

_lock = threading.Lock()
_avail = {}   # provider -> (monotonic time, (ok, reason, canary)); canary: None, or why a CLI plugin lacks notools
RAW_SLACK = 65536   # HTTP answer bytes allowed past 4 x max_out_bytes (JSON framing and escapes)


def registry(entries=None):
    """The provider registry (llm_providers.yaml, repo only), validated: unique id, known kind, api and billing; an http
    entry has an api and a base its probe starts with; an openai server says whether it accepts tools. ValueError."""
    entries = copy.deepcopy(lucy_config.base(REGISTRY)["providers"] if entries is None else entries)
    seen = set()
    for e in entries:
        pid = e.get("id")
        if not (isinstance(pid, str) and ID.fullmatch(pid)):
            raise ValueError(f"provider {e.get('name')!r}: bad id {pid!r}")
        if pid in seen:
            raise ValueError(f"duplicate provider id {pid}")
        seen.add(pid)
        if e.get("kind") not in KINDS:
            raise ValueError(f"provider {pid}: kind must be one of {', '.join(KINDS)}")
        if e.get("billing") not in BILLING:
            raise ValueError(f"provider {pid}: billing must be one of {', '.join(BILLING)}")
        if e["kind"] == "http":
            if e["id"] in lucy_config.get("models.server_bases"):
                new = lucy_config.get("models.server_bases")[e["id"]]
                parts = urllib.parse.urlsplit(new)
                if parts.scheme != "http" or not lucy_http.loopback(new) or parts.username is not None or parts.password is not None or parts.fragment:
                    raise ValueError("managed model endpoints must be credential-free loopback HTTP")
                if e.get("probe", "").startswith(e["base"]):
                    e["probe"] = new+e["probe"][len(e["base"]):]
                e["base"] = new
            if e.get("api") not in APIS:
                raise ValueError(f"provider {pid}: api must be one of {', '.join(APIS)}")
            if not isinstance(e.get("base"), str) or not e["base"].startswith(("http://", "https://")):
                raise ValueError(f"provider {pid}: base must be an http(s) URL")
            if e.get("probe") is not None and not str(e["probe"]).startswith(e["base"]):
                raise ValueError(f"provider {pid}: probe must start with base")
            if e["api"] == "openai" and not isinstance(e.get("tools"), bool):
                raise ValueError(f"provider {pid}: tools must be true or false")
    return entries


def _adapters():
    out, plugins = {}, lucy_plugins.enabled()
    for e in registry():
        if e["id"] == "claude":
            out["claude"] = ClaudeCLI()
        elif e.get("plugin") or e["kind"] == "cli":
            out[e["id"]] = plugins.get(e["id"]) or NotInstalled(e["id"])
        elif e["api"] == "ollama":
            out[e["id"]] = Ollama(e["base"], name=e["id"])
        else:
            out[e["id"]] = OpenAICompatible(e["base"], e["tools"], name=e["id"])
    return out


ADAPTERS = _adapters()


def billing(provider):
    """The registry's billing for a provider, made only stricter now: its API-key variable set, or a base off this
    machine, makes it metered. An unknown provider is unknown (counted as metered)."""
    entry = next((e for e in registry() if e["id"] == provider), None)
    if entry is None:
        return "unknown"
    keys = KEY_VARS.get(provider, ())+(KEY_VARS["openai"] if entry.get("api") == "openai" else ())
    if any(os.environ.get(k) for k in keys):
        return "metered"
    base = getattr(ADAPTERS.get(provider), "base", None) or entry.get("base")
    if base and not lucy_http.loopback(base):
        return "metered"
    return entry["billing"]


KEPT_LOCAL = "kept local (stacks.cloud_kinds)"   # the reason a fenced call skips a cloud route


def local_route(provider):
    """True only for a provider whose text stays on this machine: an http entry whose base is on loopback and whose
    billing (made stricter by billing()) is local. A CLI provider (claude, codex, gemini, any plugin) is never local,
    nor is an unknown one."""
    entry = next((e for e in registry() if e["id"] == provider), None)
    if entry is None or entry["kind"] != "http" or entry.get("plugin"):
        return False
    base = getattr(ADAPTERS.get(provider), "base", None) or entry.get("base")
    return bool(base) and lucy_http.loopback(base) and billing(provider) == "local"


def local_profile(name):
    """True when every route of a profile (the primary and each fallback) is local_route; ValueError for an unknown
    profile."""
    return all(local_route(provider) for provider, _ in route(name))


def _fenced(prompt, data):
    """The local-only mark in either form, escaped or not (stacks.fenced)."""
    return lucy_stacks.fenced(prompt) or lucy_stacks.fenced(data)


class Result(NamedTuple):
    text: str
    usage: dict
    provider: str
    model: str | None
    ms: int
    outcome: str
    error: str

    @property
    def ok(self):
        return self.outcome == "ok"


def reset():
    """Forget cached availability (tests, or after the owner installs a CLI)."""
    with _lock:
        _avail.clear()


def _legacy(name):
    """A personal lazy.models.* override not yet moved by migrate(), read-only; None when absent or not a model name."""
    new = f"lucytop.yaml:llm.profiles.{name}.model"
    old = next((o for o, n in lucy_config.MOVED_KEYS.items() if n == new), None)
    if old is None:
        return None
    mine = lucy_config.overrides().get("lucytop.yaml") or {}
    node = mine
    for part in new.partition(":")[2].split("."):
        node = node.get(part) if isinstance(node, dict) else None
    if node is not None:
        return None   # the new key is set: it wins
    node = mine
    for part in old.partition(":")[2].split("."):
        node = node.get(part) if isinstance(node, dict) else None
    return node if isinstance(node, str) and MODEL.fullmatch(node) else None


def profile(name):
    """llm.profiles.<name> as a dict (plus "name"); ValueError for an unknown profile. Never writes anything."""
    if not isinstance(name, str) or name not in (lucy_config.get("llm.profiles") or {}):
        raise ValueError(f"unknown LLM profile {name!r}")
    out = {field: copy.deepcopy(lucy_config.get(f"llm.profiles.{name}.{field}")) for field in FIELDS}
    legacy = _legacy(name)
    if legacy is not None:
        out["model"] = legacy
    out["name"] = name
    return out


def migrate():
    """Move personal lazy.models.* overrides to their llm.profiles keys (one settings version each). Run once from the
    collector's start and from --install/--upgrade, never from profile(). Returns the old keys that moved."""
    import lucytop.lucy.settings as lucy_settings
    return [old for old, new in lucy_config.MOVED_KEYS.items() if lucy_settings.move_key(old, new)]


def _model(model):
    if model is not None and not (isinstance(model, str) and MODEL.fullmatch(model)):
        raise ValueError(f"bad model name {str(model)[:80]!r}")
    return model


def _routes(name, model=None):
    """[(provider, model, allow_metered)]: the primary, then each fallback ("id", "id:model" or {provider, model,
    allow_metered})."""
    p = profile(name)
    out = [(p["provider"], _model(model) if model is not None else p["model"], False)]
    for item in p["fallbacks"] or []:
        if isinstance(item, dict):
            out.append((str(item.get("provider")), item.get("model") or None, item.get("allow_metered") is True))
        else:
            provider, _, fallback = str(item).partition(":")
            out.append((provider, fallback or None, False))
    return out


def route(name, model=None):
    """[(provider, model)]: the profile's primary (model= overrides its model only), then each fallback."""
    return [(provider, chosen) for provider, chosen, _ in _routes(name, model)]


def _metered(routes, i):
    """The metered rule for route i: a fallback may not move to a metered provider from one that isn't, unless that
    fallback entry allows it."""
    provider, _, allow = routes[i]
    if i and not allow and billing(provider) in METERED and billing(routes[0][0]) not in METERED:
        return f"fallback {provider} is metered; the profile must allow_metered"
    return None


def available(provider):
    """(ok, reason) for a provider, cached for llm.availability_seconds."""
    return _state(provider)[:2]


def _state(provider):
    """(ok, reason, canary), cached for llm.availability_seconds. canary is None, or for a CLI plugin whose cached
    no-tools canary has not passed (for its current version, within llm.canary_seconds) the reason it lacks notools."""
    adapter = ADAPTERS.get(provider)
    if adapter is None:
        return False, f"unknown provider {provider}", None
    if adapter.http and provider in lucy_config.get("models.server_bases"):
        if not hasattr(adapter, "_override_base"):
            adapter._override_base = adapter.base
        entry = next(e for e in registry() if e["id"] == provider)
        if adapter.base != entry["base"]:
            adapter.base = entry["base"]
            with _lock:
                _avail.pop(provider, None)
    elif adapter.http and hasattr(adapter, "_override_base"):
        adapter.base = adapter._override_base
        del adapter._override_base
        with _lock:
            _avail.pop(provider, None)
    now, ttl = time.monotonic(), float(lucy_config.get("llm.availability_seconds"))
    with _lock:
        hit = _avail.get(provider)
        if hit and now-hit[0] < ttl:
            return hit[1]
    got = (*adapter.available(), None)
    if isinstance(adapter, lucy_plugins.CLIPlugin):   # fail closed: no verdict known, no notools
        import lucytop.llm.canary as lucy_canary
        got = (*got[:2], lucy_canary.verdict(adapter) if got[0] else f"{provider}: no-tools canary not run")
    with _lock:
        _avail[provider] = (now, got)
    return got


def _caps(provider, model):
    """The adapter's capabilities with this model; a CLI plugin's notools comes only from its passing canary."""
    adapter = ADAPTERS[provider]
    caps = adapter.caps_for(model)
    if isinstance(adapter, lucy_plugins.CLIPlugin):
        ok, _, canary = _state(provider)
        caps = (caps-{"notools"}) | ({"notools"} if ok and canary is None else set())
    return caps


def _problems(name, p, provider, model):
    if provider not in ADAPTERS:
        return [f"unknown provider {provider}"]
    try:
        _model(model)
    except ValueError as exc:
        return [f"{provider}: {exc}"]
    ok, why = available(provider)
    if not ok:
        return [f"{provider}: {why}"]
    caps, canary = (_caps(provider, model), _state(provider)[2]) if p["needs"] else ((), None)
    return [canary if need == "notools" and canary else f"{provider} lacks {need} (needed by {name})"
            for need in p["needs"] or [] if need not in caps]


def check(name):
    """Problems per route (unknown provider, not available, a missing capability, the metered rule); empty = ready."""
    p, out, routes = profile(name), [], _routes(name)
    for i, (provider, model, _) in enumerate(routes):
        metered = _metered(routes, i)
        out += [x for x in ([metered] if metered else _problems(name, p, provider, model)) if x not in out]
    return out


PAUSE_WAIT = 1.0   # seconds start() may spend reading the pause flag; longer counts as paused (fail closed)


def _paused(source):
    """True when the global pause blocks this source (pause.blocks). A source the pause never covers reads nothing; for
    the others the read is bounded by PAUSE_WAIT on a helper thread, and a store that cannot be read in time blocks."""
    if source not in lucy_pause.PAUSED_SOURCES:
        return False
    box = []
    def read():
        try:
            with lucy_store.connect() as db:
                box.append(bool(lucy_pause.blocks(db, source)))
        except Exception:
            box.append(True)
    thread = threading.Thread(target=read, daemon=True, name="llm-pause-check")
    thread.start()
    thread.join(PAUSE_WAIT)
    return box[0] if box else True


def _signal(pid, sig):
    try:
        os.killpg(pid, sig)
    except (ProcessLookupError, PermissionError):
        pass


def _signed_out(error):
    """True when a failed CLI's error says it cannot answer at all (not signed in, auth refused): llm.unavailable_when,
    case-insensitive substrings."""
    low = str(error or "").lower()
    return any(str(s).lower() in low for s in lucy_config.get("llm.unavailable_when") or [] if str(s).strip())


def _masked(text):
    return lucy_store.mask_text(text)[0]


class Call:
    """A running (or finished) gateway call. poll() never blocks; wait(timeout) waits at most timeout seconds."""

    def __init__(self, name, p, source, task, provider, model, in_bytes):
        self.name, self.profile, self.source, self.task = name, p, source, task
        self.provider, self.model, self.in_bytes = provider, model, in_bytes
        self._done, self._lock = threading.Event(), threading.Lock()
        self._result, self._proc, self._cancelled = None, None, False
        self._http, self._sock, self._scratch = False, None, None
        self._adapter = None   # the chosen route's adapter (its unwrap() reads a CLI's JSON answer and token counts)
        self._lease = None
        self._began = time.monotonic()   # the timeout counts from start(), route choice included
        self.work = lucy_message.current()   # what the caller was answering, for the llm.call
        self.local_only, self.route_local = False, None   # the call carried the local-only mark; its route was local

    def _finish(self, outcome, error="", text="", out_bytes=0, truncated=False, ms=0, tokens=None):
        if self._lease is not None:
            self._lease.close()
            self._lease = None
        result = Result(text, {"in_bytes": self.in_bytes, "out_bytes": out_bytes, "truncated": truncated, **(tokens or {})},
                        self.provider, self.model, ms, outcome, error)
        if self._scratch is not None:
            shutil.rmtree(self._scratch, ignore_errors=True)   # links are unlinked, never followed
        try:
            _account(self, result)
        except Exception:
            pass   # accounting never strands a call
        finally:
            self._result = result
            self._done.set()
        return self

    def _route(self, routes, prompt, data, cwd, timeout, scratch, tools=None):
        """On the Call's own thread: choose the first usable route (availability and capability checks may probe a
        server or run a CLI's --version, never on the caller's thread), then run it here."""
        p, reasons, refused, fenced = self.profile, [], False, _fenced(prompt, data)
        self.local_only = fenced
        for i, (chosen, chosen_model, _) in enumerate(routes):
            kept = fenced and not local_route(chosen)
            metered = f"{chosen}: {KEPT_LOCAL}" if kept else _metered(routes, i)
            refused = refused or bool(metered)
            lease_error = None
            if not metered and local_route(chosen) and chosen in ADAPTERS and ADAPTERS[chosen].http:
                from lucytop.plane import api
                try:
                    self._lease = api.Client()
                    self._lease.request("lease.acquire", {"server":chosen, "model":chosen_model})
                except (FileNotFoundError, ConnectionRefusedError):
                    self._lease = None   # an already-running adopted server still works while lucyd is down
                except (OSError, ValueError) as exc:
                    lease_error = str(exc)
                    if self._lease is not None:
                        self._lease.close()
                        self._lease = None
            why = [metered or lease_error] if metered or lease_error else _problems(self.name, p, chosen, chosen_model)
            if not why:
                break
            if self._lease is not None:
                self._lease.close()
                self._lease = None
            reasons += [x for x in why if x not in reasons]
        else:
            chosen = None
        with self._lock:
            if chosen is not None:
                self.provider, self.model = chosen, chosen_model
                self.route_local = local_route(chosen)
                self._http = ADAPTERS[chosen].http
            cancelled = self._cancelled
        if cancelled:
            return self._finish("cancelled", "cancelled")
        if chosen is None:
            return self._finish("refused" if refused else "unavailable", "; ".join(reasons))
        if _paused(self.source):
            return self._finish("paused", "paused while choosing the route")
        adapter = self._adapter = ADAPTERS[chosen]
        if adapter.http:
            try:
                request = adapter.request(prompt, data.decode(), chosen_model)
            except ValueError as exc:
                return self._finish("unavailable", str(exc))
            return self._exchange(adapter, request, timeout)
        if isinstance(adapter, lucy_plugins.CLIPlugin):
            folder = scratch if scratch is not None else tempfile.mkdtemp(prefix="lucytop-llm-")
            self._scratch = None if scratch is not None else folder
            try:
                spec = lucy_plugins.prepare(adapter, folder)
            except (OSError, ValueError, NotImplementedError) as exc:
                return self._finish("unavailable", _masked(f"{chosen}: lockdown failed: {exc}")[:ERROR_CHARS])
            return self._run(adapter.argv(prompt, chosen_model)+spec["args"], data, spec["cwd"], timeout, spec["env"])
        if tools and getattr(adapter, "serves_mcp", False):   # others answer with a JSON need block instead
            return self._run(adapter.argv(prompt, chosen_model, server=tools[1], grant=tools[0]), data, cwd, timeout)
        return self._run(adapter.argv(prompt, chosen_model), data, cwd, timeout)

    def _run(self, argv, data, cwd, timeout, env=None):
        try:
            proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    cwd=cwd, env=env, start_new_session=True)
        except OSError as exc:
            return self._finish("failed", _masked(str(exc))[:ERROR_CHARS])
        with self._lock:
            self._proc = proc
            cancelled = self._cancelled
        if cancelled:   # cancel() came while the route was chosen: it found no process to stop
            _signal(proc.pid, signal.SIGTERM)
        self._wait(data, timeout, self._began)

    def _wait(self, data, timeout, began):
        """Read stdout and stderr as they come, keeping at most max_out_bytes+1 and ERR_KEEP bytes. Past the output cap
        the process group is stopped and the call is ok, truncated; past the timeout it is killed (timeout)."""
        proc, outcome, error = self._proc, "ok", ""
        cap, out, err, truncated = int(self.profile["max_out_bytes"]), bytearray(), bytearray(), False
        threading.Thread(target=_feed, args=(proc.stdin, data), daemon=True, name=f"llm-{self.name}-in").start()
        sel, deadline = selectors.DefaultSelector(), began+timeout
        try:
            for pipe, kept in ((proc.stdout, out), (proc.stderr, err)):
                os.set_blocking(pipe.fileno(), False)
                sel.register(pipe, selectors.EVENT_READ, kept)
            while sel.get_map():
                left = deadline-time.monotonic()
                if left <= 0:
                    outcome, error = "timeout", f"no answer within {timeout:g} s"
                    break
                for key, _ in sel.select(min(left, .5)):
                    try:
                        chunk = os.read(key.fd, 65536)
                    except (BlockingIOError, InterruptedError):
                        continue
                    except OSError:
                        chunk = b""
                    if not chunk:
                        sel.unregister(key.fileobj)
                        continue
                    kept = key.data
                    kept += chunk[:max(0, (cap+1 if kept is out else ERR_KEEP)-len(kept))]
                if len(out) > cap:
                    truncated = True
                    break
        except (OSError, ValueError) as exc:
            outcome, error = "failed", _masked(str(exc))[:ERROR_CHARS]
        finally:
            sel.close()
        if truncated:
            _signal(proc.pid, signal.SIGTERM)
            try:
                proc.wait(KILL_AFTER)
            except subprocess.TimeoutExpired:
                pass
        elif outcome == "ok":
            try:
                proc.wait(max(.01, deadline-time.monotonic()))
            except subprocess.TimeoutExpired:
                outcome, error = "timeout", f"no answer within {timeout:g} s"
        if proc.poll() is None:   # still running (timeout, failure, or ignored SIGTERM): the group goes; never after
            _signal(proc.pid, signal.SIGKILL)   # the leader is reaped, so its pid can never name another group
            try:
                proc.wait(2)
            except subprocess.TimeoutExpired:
                pass
        for pipe in (proc.stdout, proc.stderr):
            try:
                pipe.close()
            except OSError:
                pass
        ms = int((time.monotonic()-began)*1000)
        with self._lock:
            cancelled = self._cancelled
        if cancelled:
            outcome, error = "cancelled", "cancelled"
        elif outcome == "ok" and not truncated and proc.returncode != 0:
            text = bytes(err or out).decode("utf-8", "replace").strip()
            outcome, error = "failed", (_masked(text) or f"exit {proc.returncode}")[:ERROR_CHARS]
            if _signed_out(error):   # B48: a CLI that is not signed in is unavailable, not a one-off failure
                outcome = "unavailable"
        kept, got = bytes(out[:cap]), None
        if outcome == "ok" and not truncated and hasattr(self._adapter, "unwrap"):
            try:
                kept, got = self._adapter.unwrap(kept)
            except Exception:
                got = None   # accounting never costs the answer
        self._finish(outcome, error, kept.decode("utf-8", "replace") if outcome == "ok" else "", len(kept), truncated, ms, got)

    def _exchange(self, adapter, request, timeout):
        """One HTTP POST on this thread: everything bounded by the timeout, the answer by 4 x max_out_bytes (+ slack)
        before parsing and the text by max_out_bytes after; cancel() shuts the socket down."""
        url, body, headers = request
        began = self._began
        deadline, cap = began+timeout, int(self.profile["max_out_bytes"])
        outcome, error, raw, conn = "ok", "", bytearray(), None
        try:
            conn, path = lucy_http.connection(url, timeout)
            conn.connect()
            with self._lock:
                self._sock = conn.sock
                cancelled = self._cancelled
            if cancelled:
                raise ConnectionAbortedError("cancelled")
            conn.request("POST", path, body, headers)
            self._sock.settimeout(max(.01, deadline-time.monotonic()))
            resp = conn.getresponse()
            if resp.status in (401, 403):
                outcome, error = "unavailable", lucy_http.NEEDS_AUTH
            elif resp.status != 200:
                outcome, error = "failed", f"{self.provider} answered HTTP {resp.status}"
            while outcome == "ok" and not resp.isclosed():   # closed: the whole body was read
                left = deadline-time.monotonic()
                if left <= 0:
                    raise TimeoutError
                self._sock.settimeout(left)
                chunk = resp.read1(65536)
                if not chunk:
                    break
                raw += chunk
                if len(raw) > 4*cap+RAW_SLACK:
                    outcome, error = "failed", f"answer over {4*cap+RAW_SLACK} bytes"
        except TimeoutError:
            outcome, error = "timeout", f"no answer within {timeout:g} s"
        except (OSError, ValueError, http.client.HTTPException) as exc:
            outcome, error = "failed", _masked(f"{self.provider}: {exc}")[:ERROR_CHARS]
        finally:
            if conn is not None:
                _hangup(self._sock)
                conn.close()
        with self._lock:
            cancelled = self._cancelled
        text, kept, truncated, got = "", b"", False, None
        if cancelled:
            outcome, error = "cancelled", "cancelled"
        elif outcome == "ok":
            try:
                answer = adapter.parse(bytes(raw)).encode()
                got = adapter.usage(bytes(raw))
                kept, truncated = answer[:cap], len(answer) > cap
                text = kept.decode("utf-8", "ignore")
            except ValueError as exc:
                outcome, error = "failed", f"{self.provider}: {exc}"
        self._finish(outcome, error, text, len(kept), truncated, int((time.monotonic()-began)*1000), got)

    def poll(self):
        return self._result if self._done.is_set() else None

    def wait(self, timeout):
        self._done.wait(timeout)
        return self._result

    def cancel(self):
        """HTTP: shut the connection down now. CLI: SIGTERM to the process group now, SIGKILL KILL_AFTER seconds later
        (on a timer, so this never waits). While the route is still being chosen, the Call's thread ends it as cancelled
        (or stops the process it has just started)."""
        with self._lock:
            if self._done.is_set() or self._cancelled:
                return
            self._cancelled = True
            sock, proc = self._sock, self._proc
        if self._http:
            _hangup(sock)
            return
        if proc is None:
            return
        pid = proc.pid
        _signal(pid, signal.SIGTERM)
        timer = threading.Timer(KILL_AFTER, _signal, (pid, signal.SIGKILL))
        timer.daemon = True
        timer.start()


def _hangup(sock):
    if sock is not None:
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass


def _feed(pipe, data):
    """stdin on its own thread: a child that never reads cannot hold the reader up (a kill breaks the pipe)."""
    try:
        if data:
            pipe.write(data)
    except (OSError, ValueError):
        pass
    finally:
        try:
            pipe.close()
        except (OSError, ValueError):
            pass


def _account(call, result):
    """One llm_calls row, one journal entry and one llm.call event, written by the journal's queue writer."""
    p = call.profile
    model = None if result.model is None else _masked(str(result.model))[:80]
    provider = _masked(str(result.provider))[:40]
    task = None if call.task is None else _masked(str(call.task))[:200]
    usage = result.usage
    text = (f"llm {call.name} {provider}/{model or 'default'} in={usage['in_bytes']}B out={usage['out_bytes']}B "
            f"{result.ms}ms {result.outcome}")
    fields = {"profile": call.name, "role": p["role"], "provider": provider, "model": model, "ms": result.ms,
              "in_bytes": usage["in_bytes"], "out_bytes": usage["out_bytes"], "outcome": result.outcome, "task": task,
              "local_only": bool(getattr(call, "local_only", False)), "local": getattr(call, "route_local", None)}   # --audit
    row = (time.time(), p["role"], provider, model, result.ms, usage["in_bytes"], usage["out_bytes"], result.outcome, task,
           usage.get("tokens_in"), usage.get("tokens_out"), usage.get("tokens_cache_read"))

    def write(db):
        db.execute("INSERT INTO llm_calls(at,role,provider,model,ms,in_bytes,out_bytes,outcome,task,tokens_in,tokens_out,tokens_cache_read) "
                   "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", row)
        lucy_journal.record_now(db, call.source, "action", text, key=call.task)   # Lazy's calls join the request's episode
        with lucy_message.work(like=call.work):   # what the caller was answering when it asked
            lucy_store.publish(db, "llm.call", call.source, {**fields, "source": call.source}, commit=False, dst=f"engine:{provider}",
                               local_only=fields["local_only"] or None)
    lucy_journal.later(write)


def start(name, prompt, payload, *, model=None, cwd=None, source, task=None, timeout=None, provider=None, scratch=None,
          grant=(), server=None):
    """Start one call and return its Call at once. prompt is the system prompt, payload (str or bytes) goes to stdin.
    timeout: the caller's own limit (Lazy passes lazy.timeouts.total), else the profile's (locked) timeout.
    provider: run on this provider only (test()). A CLI plugin runs in scratch (the canary's, left in place) or in a
    private temporary folder removed when the call ends; cwd is then its lockdown's. grant and server (task calls only):
    the granted catalog tool names and the task tool server's argv (tasks.task_server) handed to a provider that serves
    MCP (claude); any other provider gets neither and the model asks with a JSON need block."""
    lucy_journal._check(source, "action")
    grant = tuple(grant or ())
    if server is not None and (source != "task" or not all(isinstance(a, str) and a for a in server) or not server
                               or not all(isinstance(n, str) and GRANT.fullmatch(n) for n in grant)):
        raise ValueError("a tool server is for task calls only: argv strings and catalog tool names")
    p = profile(name)
    if _paused(source):
        return Call(name, p, source, task, provider or p["provider"], None, 0)._finish("paused", f"paused: {source} calls wait for resume")
    prompt = _masked(str(prompt))
    if isinstance(payload, (bytes, bytearray)):
        payload = bytes(payload).decode("utf-8", "replace")
    data = _masked("" if payload is None else str(payload)).encode()
    n = len(prompt.encode())+len(data)
    try:
        routes = [(provider, _model(model) if model is not None else p["model"], False)] if provider else _routes(name, model)
    except ValueError as exc:
        return Call(name, p, source, task, provider or p["provider"], None, n)._finish("refused", str(exc))
    call = Call(name, p, source, task, *routes[0][:2], n)
    cap = int(p["max_in_bytes"])
    if n > cap:
        return call._finish("refused", f"input {n} bytes over the {name} cap {cap}")
    seconds = float(timeout if timeout is not None else p["timeout"])
    tools = (grant, list(server)) if server is not None else None
    threading.Thread(target=call._route, args=(routes, prompt, data, cwd, seconds, scratch, tools), daemon=True,
                     name=f"llm-{name}").start()
    return call


def call(name, prompt, payload, **same):
    """start(...) and wait for the Result (at most the timeout + 1 s). Blocks: never call it on a UI thread. An
    interrupt (Ctrl-C) while waiting cancels the call before it propagates."""
    handle = start(name, prompt, payload, **same)
    limit = float(same.get("timeout") or handle.profile["timeout"])
    try:
        result = handle.wait(limit+1)
    except BaseException:
        handle.cancel()
        raise
    if result is None:
        handle.cancel()
        result = handle.wait(2)
    return result or Result("", {"in_bytes": handle.in_bytes, "out_bytes": 0, "truncated": False}, handle.provider,
                            handle.model, int((limit+3)*1000), "timeout", "no answer")


def test(provider, model=None):
    """Run profile llm.test (one short fixed prompt) through provider; for Control's provider test (after a ⚠ confirm)."""
    return call("test", TEST_PROMPT, "", provider=provider, model=model, source="control")


def tool_probe(provider, model):
    """One explicit owner probe; only the existing read-only models tool can be called."""
    import json
    from lucytop.llm import tools
    from lucytop.plane import turns
    if not local_route(provider) or provider not in ADAPTERS or not ADAPTERS[provider].http:
        return False
    adapter = ADAPTERS[provider]
    began, lease = time.monotonic(), None
    try:
        from lucytop.plane import api
        try:
            lease = api.Client()
            lease.request("lease.acquire", {"server":provider, "model":model})
        except (FileNotFoundError, ConnectionRefusedError):
            lease = None
        url, raw, headers = adapter.request("Call the models tool exactly once with no arguments.", "Probe the local model tools.", model)
        body = json.loads(raw)
        body["tools"] = [{"type":"function", "function":{"name":"models", "description":"Read local model status",
                         "parameters":{"type":"object", "properties":{}, "additionalProperties":False}}}]
        status, answer = lucy_http.fetch(url, float(profile("test")["timeout"]), body)
        Call("test", profile("test"), "control", None, provider, model, len(raw))._finish(
            "ok" if status == 200 else "failed", ms=int((time.monotonic()-began)*1000),
            tokens=adapter.usage(json.dumps(answer).encode()))
        if status != 200 or not isinstance(answer, dict):
            return False
        response = answer.get("message") if adapter.CHAT == "/api/chat" else answer.get("choices", [{}])[0].get("message")
        calls = (response or {}).get("tool_calls") or []
        if len(calls) != 1 or calls[0].get("function", {}).get("name") != "models":
            return False
        args = calls[0]["function"].get("arguments", {})
        args = json.loads(args) if isinstance(args, str) else args
        if args != {}:
            return False
        result = turns.called("models", {}, lambda:tools.CATALOG["models"].fn(), src="tasks:model-probe")
        return not str(result).startswith("Error:")
    except (OSError, ValueError, KeyError, IndexError, TypeError, http.client.HTTPException):
        return False
    finally:
        if lease is not None:
            lease.close()


def usage(since, host=None):
    """LLM calls since a time (epoch seconds, or text such as 24h, 2d or an ISO date), grouped by provider and model,
    busiest first. The store is per host: another host's name returns nothing."""
    if host is not None and host != lucy_store.local_host():
        return []
    if isinstance(since, str):
        import lucytop.plane.readers as lucy_plane
        since = lucy_plane.parse_since(since, time.time())
    with lucy_store.connect() as db:
        rows = db.execute("SELECT provider, model, COUNT(*), SUM(outcome='ok'), AVG(ms), SUM(in_bytes), SUM(out_bytes) "
                          "FROM llm_calls WHERE at>=? AND COALESCE(outcome,'')<>'skipped: not novel' "   # the task gate's skips: no call
                          "GROUP BY provider, model ORDER BY COUNT(*) DESC, provider, model", (float(since),)).fetchall()
    return [{"provider": r[0], "model": r[1], "calls": r[2], "ok": r[3] or 0, "failed": r[2]-(r[3] or 0),
             "ms_avg": round(float(r[4] or 0), 1), "in_bytes": r[5] or 0, "out_bytes": r[6] or 0} for r in rows]


# Stateful subscription sessions. Keep the stateless adapter's no-tools, no-resume contract separate.
def voice_tools(voice):
    from lucytop.llm import tools
    if voice == "mike":
        return ()
    if voice not in ("lucy", "luke"):
        raise ValueError("unknown voice")
    return tuple(name.removeprefix(tools.PREFIX) for name in tools.allowed(voice)
                 if name.removeprefix(tools.PREFIX) not in ("pin", "forget", "events"))


def voice_argv(voice, system, sid, resume):
    import json
    from lucytop.lucy import panes
    names = voice_tools(voice)
    argv = [lucy_config.claude_cli() or "claude", "-p", "--verbose", "--input-format", "stream-json",
            "--output-format", "stream-json", "--tools", "", "--restricted", "--strict-mcp-config",
            "--setting-sources", "", "--disable-slash-commands", "--permission-prompts", "none",
            "--system-prompt", system, "--resume" if resume else "--session-id", sid]
    from lucytop.plane.auth import path as auth_path
    settings = {"permissions":{"deny":[f"Read(/{auth_path().parent.resolve()}/**)"]}}
    if names:
        key = panes.LUCY if voice == "lucy" else panes.CONTROL
        config = json.loads(panes.mcp_json(key))
        config["mcpServers"]["lucytop"]["env"]["LUCY_HOSTED"] = "1"
        settings["hooks"] = {"PreToolUse": panes.journal_hooks(key)["PreToolUse"]}
        argv += ["--mcp-config", json.dumps(config), "--allowedTools", ",".join("mcp__lucytop__"+n for n in names),
                 ]
    argv += ["--settings", json.dumps(settings)]
    return argv


def start_voice(voice, system, sid, resume):
    if _fenced(system, ""):
        raise PermissionError("local-only system prompt")
    cwd = lucy_config.data_dir()/"sessions"/voice
    lucy_config.private_folder(cwd)
    env = {k: v for k, v in os.environ.items() if k in (
        "HOME", "USER", "PATH", "LANG", "TMPDIR", "XDG_DATA_HOME", "XDG_STATE_HOME", "CLAUDE_CONFIG_DIR",
        "LUCYTOP_SOCKET", "LUCYTOP_COLLECTOR_LABEL")}
    env.update(CLAUDE_CODE_DISABLE_AUTO_MEMORY="1", CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1")
    env["LUCY_PANE"] = voice
    return subprocess.Popen(voice_argv(voice, _masked(system), sid, resume), cwd=cwd, env=env,
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True)
