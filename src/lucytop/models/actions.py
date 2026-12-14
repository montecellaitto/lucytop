"""Model actions (design 23 §9.3, plan 34 with the owner's rulings): light ones (load, unload, per-request options) are
free for Lucy while enough memory stays free; heavy ones (pull, remove, start or stop a server) are always the owner's
Decision. Every act re-checks the server live first and is journaled; every text is masked.

- light(verb, server, model, opts, by): load/unload now. A load whose estimated size is unknown, or that would leave
  less than models.free_mb_min (never below the locked floor models.light_free_mb_min) of free + inactive memory,
  becomes a `model ⬇ spends` Decision instead. Refused while F12 pauses (an owner's unload from Control still runs).
- heavy(verb, server, model, by): pull/remove become a `model ⬇` Decision (remove: deletes); the task runner carries
  an approved one out (carry) after a live re-check. A start is always a `command ▶` handed to the owner in Lazy, built
  from the adapter's fixed argv (servers.START); LucyTop never launches a server. A stop is a `model ⬇ deletes` Decision
  only for a server proven started through that command (its start record, written by the owner's own shell, names
  the approved start's ref, and the live process matches its start time, argv[0] and port right before the
  SIGTERM); any other stop is a `command ▶`.
- defaults(server, model, opts): a saved default is a propose() draft of models.defaults, never applied here."""
import os
import secrets
import shlex
import signal
import subprocess
import threading
import time

import lucytop.core.config as lucy_config
import lucytop.models.jobs as lucy_model_jobs
import lucytop.models.servers as servers
import lucytop.plane.actions as lucy_actions
import lucytop.plane.journal as lucy_journal
import lucytop.plane.pause as lucy_pause
import lucytop.plane.store as lucy_store

LIGHT = ("load", "unload")
HEAVY = ("pull", "remove", "start", "stop")
CARRIED = ("load", "unload", "pull", "remove", "stop")   # what an approved model action may do (the runner's carry)
DELETES = ("remove", "stop")
SOURCES = {"lucy": "lucy-claude", "control": "control", "task": "task"}
NOT_RUNNING = "server not running"
PAUSED = "paused (F12): model actions wait for resume"
GIB = 1 << 30


def _text(value):
    return lucy_store.mask_text(str(value))[0]


def _journal(by, text, kind="action"):
    lucy_journal.record(SOURCES.get(by, "control"), kind, _text(text))


def _find(server):
    """The candidate entry for a server id (registry, extra port or listening process); ValueError for none."""
    entry = next((e for e in lucy_model_jobs.candidates() if e["id"] == server), None)
    if entry is None:
        raise ValueError(_text(f"no model server {server!r}"))
    return entry


def live(server):
    """(Server, adapter) probed now: the live re-check before every act."""
    return lucy_model_jobs._identify(_find(server))


def _memory_rows():
    """A memory reading taken now (jobs/metrics.py memory: vm_stat and sysctl, bounded); tests swap in a fake."""
    import lucytop.jobs.metrics as lucy_metrics
    return lucy_metrics.memory()


def _paused():
    with lucy_store.connect() as db:
        return lucy_pause.blocks(db, "action")


def parse_defaults(text):
    """"num_ctx=8192 keep_alive=30m" -> {"num_ctx": 8192, "keep_alive": "30m"} (whole numbers become ints)."""
    out = {}
    for word in str(text or "").split():
        key, sep, value = word.partition("=")
        if sep:
            out[key] = int(value) if value.isdigit() else value
    return out


def saved_defaults(server, model):
    return parse_defaults((lucy_config.get("models.defaults") or {}).get(f"{server} · {model}"))


def _estimate(adapter, model):
    """The model's size in bytes from the server's own list, or None (unknown, or the list fails)."""
    try:
        listed = adapter.models()
    except Exception:
        return None
    m = next((m for m in listed if m["name"] == lucy_store.mask(model)), None)
    return m["size"] if m and isinstance(m.get("size"), int) and m["size"] > 0 else None


def _propose(kind, title, risk, by, payload):
    with lucy_store.connect() as db:
        return lucy_actions.propose(db, kind, title, risk, by, payload)


def light(verb, server, model, opts=None, by="lucy") -> str:
    """Load or unload a model now (one line: "OK: …", "Decision #n: …" or "Error: …")."""
    if verb not in LIGHT:
        return f"Error: {verb!r} is not a light model action ({', '.join(LIGHT)})"
    model = str(model or "").strip()
    if not model:
        return "Error: a model name is required"
    try:
        if _paused() and (by == "lucy" or verb == "load"):
            return f"Error: {PAUSED}"
        s, a = live(server)
        if not s["up"]:
            return f"Error: {NOT_RUNNING}"
        if verb == "unload":
            out = a.unload(model)
        else:
            opts = servers.check_opts({**saved_defaults(server, model), **dict(opts or {})})
            a._need("load")
            est, mem = _estimate(a, model), lucy_model_jobs.memory_free(_memory_rows())
            limit = lucy_model_jobs.threshold()
            if est is None or mem["free"] is None or est > mem["free"]-limit:
                why = ("its size is unknown" if est is None else "free memory is unknown" if mem["free"] is None else
                       f"it would leave {(mem['free']-est)/GIB:.1f} GiB free (threshold {limit/GIB:.1f} GiB)")
                i = _propose("model", f"load {model} on {server}", "spends", by,
                             {"verb": "load", "server": server, "model": model, "opts": opts})
                _journal(by, f"load {model} on {server} asks the owner (decision #{i}): {why}", "approval")
                return _text(f"Decision #{i}: load {model} on {server} waits for the owner ({why})")
            out = a.load(model, opts)
    except (servers.Unsupported, ValueError) as exc:
        return f"Error: {_text(exc)}"
    except Exception as exc:
        _journal(by, f"{verb} {model} on {server} failed: {type(exc).__name__}: {exc}", "error")
        return f"Error: {_text(type(exc).__name__+': '+str(exc))}"
    _journal(by, f"{verb} {model} on {server}: {out}")
    return f"OK: {out}"


def folder():
    """<data folder>/models (0700): the start command's log and pid files."""
    path = lucy_config.data_dir()/"models"
    if path.is_symlink():
        raise ValueError(f"{path} is a symlink; refused")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(path, 0o700)
    return path


def _kind(server, s):
    """The server's kind: from its live reply, else from the newest stored model_servers record, else Ollama for an
    api ollama registry entry; None when nothing says."""
    if s["up"] and s["caps"]:
        return s["kind"]
    with lucy_store.connect() as db:
        for r in lucy_model_jobs.state(db)["servers"]:
            if r.get("id") == server and r.get("up") and r.get("caps"):
                return r.get("kind")
    entry = _find(server)
    return "ollama" if entry.get("api") == "ollama" else None


def _record_path(server):
    return lucy_config.data_dir()/"models"/f"{server}.start"


def start_command(server, kind, port, token):
    """The one line handed to Lazy: the fixed argv under nohup, detached and disowned (it outlives Lazy's pane), its
    output in <data>/models/<id>.log; then the owner's own shell writes the start record <data>/models/<id>.start
    (0700 folder): pid, the process's start time (ps -o lstart=), argv0, port and the start action's ref."""
    argv = servers.START.get(kind)
    if argv is None:
        raise ValueError(_text(f"start not supported by {server} (kind {kind or 'unknown'})"))
    base = folder()
    log, rec = shlex.quote(str(base/(server+".log"))), shlex.quote(str(_record_path(server)))
    return (f"nohup {shlex.join(argv)} >>{log} 2>&1 </dev/null & disown; "
            f"printf 'pid=%s\\nlstart=%s\\nargv0=%s\\nport=%s\\nref=%s\\n' \"$!\" \"$(ps -o lstart= -p $!)\" "
            f"{shlex.quote(argv[0])} {int(port)} {token} >{rec}")


def _argv0(pid):
    """The live executable of pid (ps -o comm=), bounded; "" when it cannot be read."""
    try:
        p = subprocess.run(["ps", "-o", "comm=", "-p", str(int(pid))], capture_output=True, text=True, timeout=2)
    except (OSError, subprocess.SubprocessError, ValueError):
        return ""
    return p.stdout.strip() if p.returncode == 0 else ""


def _alive(pid):
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except (PermissionError, ValueError, OverflowError):
        return False
    return True


def _signal(pid, sig):
    os.kill(int(pid), sig)


def _lstart(pid):
    """The live process's start time (ps -o lstart=), bounded; "" when it cannot be read."""
    try:
        p = subprocess.run(["ps", "-o", "lstart=", "-p", str(int(pid))], capture_output=True, text=True, timeout=2)
    except (OSError, subprocess.SubprocessError, ValueError):
        return ""
    return " ".join(p.stdout.split()) if p.returncode == 0 else ""


def _listens(pid, port):
    """True when pid listens on TCP port (lsof, bounded)."""
    try:
        p = subprocess.run(["lsof", "-nP", "-a", "-p", str(int(pid)), f"-iTCP:{int(port)}", "-sTCP:LISTEN", "-t"],
                           capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.SubprocessError, ValueError):
        return False
    return p.returncode == 0 and str(int(pid)) in p.stdout.split()


def _read_record(server):
    path = _record_path(server)
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_uid != os.getuid():
            return None
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    rec = {}
    for line in text.splitlines():
        key, sep, value = line.partition("=")
        if sep:
            rec[key.strip()] = " ".join(value.split())
    if not all(rec.get(k) for k in ("pid", "lstart", "argv0", "port", "ref")) or not rec["pid"].isdigit() \
            or not rec["port"].isdigit():
        return None
    rec["pid"], rec["port"] = int(rec["pid"]), int(rec["port"])
    return rec


def proof(db, server, kind):
    """(pid, reason): the pid of a server proven started through LucyTop's start command, or (None, why not). Every
    check must hold: the start record names the ref of a start command for this server that was approved and handed
    to Lazy (done); the process is alive with the recorded start time (no pid reuse); its executable is the adapter's
    argv[0]; it listens on the recorded port. A record whose process is gone or was replaced is deleted."""
    rec = _read_record(server)
    if rec is None:
        return None, "no start record"
    row = db.execute("SELECT id FROM actions WHERE kind='command' AND state='done' AND json_extract(payload,'$.verb')='start' "
                     "AND json_extract(payload,'$.model_server')=? AND json_extract(payload,'$.ref')=?",
                     (server, rec["ref"])).fetchone()
    if row is None:
        return None, "the start record matches no approved start"
    argv0 = (servers.START.get(kind) or ("",))[0]
    pid = rec["pid"]
    if not _alive(pid) or _lstart(pid) != rec["lstart"]:
        _record_path(server).unlink(missing_ok=True)   # the server is gone (or its pid was reused): a stale record
        return None, f"pid {pid} is no longer the server started by #{row[0]}"
    if not argv0 or rec["argv0"] != argv0 or os.path.basename(_argv0(pid)) != argv0:
        return None, _text(f"pid {pid} is not {argv0 or kind}")
    if not _listens(pid, rec["port"]):
        return None, f"pid {pid} does not listen on port {rec['port']}"
    return pid, ""


def _stop_command(server, s, by):
    if not s.get("pid"):
        raise ValueError(_text(f"no pid known for {server}: it was not started through LucyTop; stop it where it runs"))
    return _propose("command", f"stop model server {server} (pid {s['pid']})", "deletes", by,
                    {"command": f"kill -TERM {int(s['pid'])}", "model_server": server, "verb": "stop"})


def heavy(verb, server, model=None, by="lucy") -> int:
    """File the owner's Decision for a heavy act; returns the action id. ValueError when it cannot be asked for."""
    if verb not in HEAVY:
        raise ValueError(f"{verb!r} is not a heavy model action ({', '.join(HEAVY)})")
    entry = _find(server)
    if verb in ("pull", "remove"):
        model = str(model or "").strip()
        if not model:
            raise ValueError("a model name is required")
        return _propose("model", f"{verb} {model} on {server}", "deletes" if verb in DELETES else "spends", by,
                        {"verb": verb, "server": server, "model": model})
    s, _ = lucy_model_jobs._identify(entry)
    if verb == "start":
        if s["up"]:
            raise ValueError(_text(f"{server} is already running"))
        token = secrets.token_hex(8)
        return _propose("command", f"start model server {server}", "spends", by,
                        {"command": start_command(server, _kind(server, s), lucy_model_jobs._port(entry["base"]), token),
                         "model_server": server, "verb": "start", "ref": token})
    with lucy_store.connect() as db:
        pid, _ = proof(db, server, s.get("kind"))
    if pid is not None:
        return _propose("model", f"stop model server {server} (pid {pid})", "deletes", by,
                        {"verb": "stop", "server": server, "pid": pid})
    return _stop_command(server, s, by)


def carry(db, a, stop=None) -> tuple:
    """The task runner's executor for an approved model action: (ok, note). Re-checks live first (a server that is not
    running fails, never retried); a pull streams with models.pull progress events and ends early when stop is set."""
    p = a.payload
    verb, server, model = p.get("verb"), p.get("server"), p.get("model")
    if verb not in CARRIED:
        return False, f"unknown model verb {verb!r}"
    if lucy_pause.blocks(db, "action"):
        return False, PAUSED
    try:
        s, adapter = live(server)
    except ValueError as exc:
        return False, _text(exc)
    if not s["up"]:
        return False, NOT_RUNNING
    stop = stop or threading.Event()
    try:
        if verb == "stop":
            pid, why = proof(db, server, s["kind"])
            if pid is None or pid != p.get("pid"):
                why = why or f"the proven pid is {pid}, not {p.get('pid')}"
                try:
                    handed = f"; filed #{_stop_command(server, s, 'task')} (a command for you)"
                except ValueError:
                    handed = "; stop it where it runs"
                return False, _text(f"not signalled: {why}{handed}")
            _signal(pid, signal.SIGTERM)
            _record_path(server).unlink(missing_ok=True)
            out = f"stopped {server} (SIGTERM to pid {pid})"
        elif verb == "pull":
            last = [-1.0]
            def progress(fraction):
                if fraction-last[0] >= 0.05 or fraction >= 1.0:
                    last[0] = fraction
                    lucy_store.publish(db, "models.pull", "task", {"action": a.id, "server": server, "model": model,
                                                                   "fraction": round(fraction, 3)})
            out = adapter.pull(model, progress, stop)
            if out == "stopped":
                return False, "stopped: paused (F12) or LucyTop stopping"
        elif verb == "remove":
            out = adapter.remove(model)
        elif verb == "load":
            out = adapter.load(model, servers.check_opts(p.get("opts") or {}))
        else:
            out = adapter.unload(model)
    except (servers.Unsupported, ValueError) as exc:
        return False, _text(exc)
    except Exception as exc:
        return False, _text(f"{type(exc).__name__}: {exc}")
    lucy_journal.record_now(db, "task", "action", _text(f"{verb} {model or ''} on {server}: {out}".replace("  ", " ")),
                            refs={"action": a.id})
    return True, _text(out)


def defaults(server, model, opts):
    """A saved default for a model is a propose() draft of models.defaults (key "<server> · <model>", value
    "num_ctx=8192 keep_alive=30m"); nothing applies until the owner approves it. Returns the draft."""
    import yaml
    import lucytop.lucy.drafts as lucy_drafts
    opts = servers.check_opts(opts)
    if not opts:
        raise ValueError("no options to save")
    current = dict(lucy_config.get("models.defaults") or {})
    current[f"{server} · {model}"] = " ".join(f"{k}={opts[k]}" for k in servers.OPTS if k in opts)
    return lucy_drafts.create("setting", "lucytop.yaml:models.defaults", yaml.safe_dump(current, allow_unicode=True, sort_keys=True).strip(),
                              f"saved defaults for {model} on {server}")
