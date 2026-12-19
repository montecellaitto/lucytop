"""Folder tools and their host (Beta 3 M1; design 56, 52 §4): a tool is a small program with a contract, a folder
<name>/ with tool.yaml, the program, a README and recorded runs (test/*.yaml). LucyTop's own are in tools/ (BUILTIN), the
owner's and the voices' in <data folder>/tools/, never the repo.

tool.yaml: name (the folder's), purpose, outputs (what comes back, one line), grade (read, light, heavy), needs (NEEDS), roles (lucy, luke, task), platforms,
timeout (seconds), run (the program's file, default "run") and inputs {name: {type, default, desc, min, max, choices}}.

- **Approval is a hash.** digest() covers every file's path, execute bit and bytes. A tool is inert until the owner
  approves its folder as it is (approve(), an owner door only); any changed byte makes it inert again. A built-in is
  approved by its hash here in code. What runs is a private copy whose own hash was checked, never the folder.
- **Grades have floors in code.** A tool that needs screen, input or network is heavy whatever its tool.yaml says. needs
  is what the tool declares, shown to the owner with its code: nothing here stops a tool that doesn't declare one.
- **One catalog.** llm/tools.py CATALOG.get(name) finds an approved folder tool, so chains, task grants, request_tool and
  the voices (tool_list, tool_run, tool_run_heavy) use the same one. It never widens a pre-allowed list, and a folder
  tool never takes a catalog tool's name.
- **run()**: inputs checked and masked, given as `--name value`; no shell, no stdin, its own process group, a scratch
  working folder deleted after, killed at its timeout with its children; the output masked and bounded. What it writes in
  $LUCYTOP_OUT and its output are kept in <data folder>/artifacts/<name>/<run>/ (the newest tools.keep_runs). It runs with
  LUCY_PANE=tool, so every owner door that asks refuses it. Each run is one journal row.

A voice's draft (propose()) is a `newtool` Decision holding the files; approving it writes and approves the folder."""
import contextlib
import hashlib
import json
import os
import re
import secrets
import select
import shutil
import signal
import string
import subprocess
import sys
import tempfile
import time
import unicodedata
from pathlib import Path
from typing import NamedTuple

import yaml

import lucytop.core.config as lucy_config
import lucytop.plane.store as lucy_store

NAME = re.compile(r"[a-z][a-z0-9_-]{0,39}")
INPUT = re.compile(r"[a-z][a-z0-9_-]{0,31}")
GRADES = ("read", "light", "heavy")
NEEDS = ("screen", "input", "network", "files")
HEAVY_NEEDS = ("screen", "input", "network")   # a floor in code: needing one of these is heavy
ROLES = ("lucy", "luke", "task")
TYPES = ("text", "path", "int", "float", "bool")
KEYS = ("name", "purpose", "outputs", "grade", "needs", "roles", "platforms", "timeout", "run", "inputs")
MAX_FILES = 200
APPROVED = "tools.approved."   # state meta: + the tool's name -> {hash, at, by}
DOORS = ("cli", "control")     # where the owner approves a tool
SKIP = (".DS_Store", "__pycache__")   # never hashed, so never copied or run
SOURCE = {"lucy": "lucy-claude", "luke": "lucy-claude", "task": "task", "owner": "user"}
KEEP_ENV = ("PATH", "HOME", "LANG", "LC_ALL", "LC_CTYPE", "TZ", "USER", "LOGNAME")
USAGE = "--tools list | new NAME | show NAME | approve NAME | test NAME | revoke NAME"
# LucyTop's own tools (tools/<name>/) by the hash of the folder as shipped: a change to one is a change to this line
BUILTIN = {"memory-by-app": "63de3ad179f20e0f29c344dbfbc6c1664d176721aaa20e5ea7f928d3de9c5a4a"}


class Spec(NamedTuple):
    name: str
    purpose: str
    outputs: str
    grade: str       # as held: the floor applied
    asked: str       # as tool.yaml says
    needs: tuple
    roles: tuple
    platforms: tuple
    timeout: int
    run: str
    inputs: dict


# -- the folder -------------------------------------------------------------------------------------------------------

def personal():
    return lucy_config.private_folder(lucy_config.data_dir()/"tools")


def folder(name):
    """A tool's folder: LucyTop's own, else the owner's; None for no such tool."""
    if not isinstance(name, str) or not NAME.fullmatch(name):
        return None
    where = lucy_config.ROOT/"tools"/name if name in BUILTIN else lucy_config.data_dir()/"tools"/name
    return where if where.is_dir() and not where.is_symlink() else None


def read(where):
    """{relative path: (bytes, executable)} of a tool's folder. ValueError for a link, a special file or one too large."""
    out, room = {}, int(lucy_config.get("tools.max_kb"))*1024
    for base, dirs, names in os.walk(where):
        dirs[:] = sorted(d for d in dirs if d not in SKIP)
        for n in sorted([*names, *(d for d in dirs if os.path.islink(os.path.join(base, d)))]):
            path = Path(base)/n
            if n in SKIP:
                continue
            if path.is_symlink() or not path.is_file():
                raise ValueError(f"{path.relative_to(where)}: only plain files in a tool's folder")
            with open(path, "rb") as f:
                data = f.read(room+1)
            room -= len(data)
            if room < 0 or len(out) >= MAX_FILES:
                raise ValueError(f"a tool's folder holds at most {lucy_config.get('tools.max_kb')} KB in {MAX_FILES} files")
            out[path.relative_to(where).as_posix()] = (data, bool(path.stat().st_mode & 0o100))
    return out


def _hash(files):
    h = hashlib.sha256()
    for rel in sorted(files):
        data, runs = files[rel]
        h.update(json.dumps([rel, runs, len(data)]).encode()+b"\n"+data)
    return h.hexdigest()


def digest(where):
    return _hash(read(where))


def parse(name, files) -> Spec:
    """The contract in a folder's files, checked whole (ValueError says what is wrong)."""
    if "tool.yaml" not in files:
        raise ValueError("no tool.yaml")
    try:
        d = yaml.safe_load(files["tool.yaml"][0].decode("utf-8"))
    except (yaml.YAMLError, UnicodeDecodeError) as exc:
        raise ValueError(f"tool.yaml: {str(exc).splitlines()[0]}") from None
    if not isinstance(d, dict):
        raise ValueError("tool.yaml: expected a mapping")
    if set(d)-set(KEYS):
        raise ValueError("tool.yaml: unknown "+", ".join(sorted(map(str, set(d)-set(KEYS)))))
    if d.get("name") != name:
        raise ValueError(f"tool.yaml: name must be the folder's, {name}")
    if not isinstance(d.get("purpose"), str) or not 0 < len(d["purpose"]) <= 200:
        raise ValueError("tool.yaml: purpose is one line of at most 200 characters")
    if not isinstance(d.get("outputs", ""), str) or len(d.get("outputs", "")) > 300:
        raise ValueError("tool.yaml: outputs is one line of at most 300 characters")
    if d.get("grade") not in GRADES:
        raise ValueError(f"tool.yaml: grade is one of {', '.join(GRADES)}")
    lists = {}
    for key, known, default in (("needs", NEEDS, ()), ("roles", ROLES, ROLES), ("platforms", ("darwin", "linux"), ("darwin", "linux"))):
        got = d.get(key, default)
        if not isinstance(got, (list, tuple)) or any(x not in known for x in got):
            raise ValueError(f"tool.yaml: {key} is a list of {', '.join(known)}")
        lists[key] = tuple(got)
    timeout, most = d.get("timeout", 60), int(lucy_config.get("tools.max_seconds"))
    if isinstance(timeout, bool) or not isinstance(timeout, int) or not 1 <= timeout <= most:
        raise ValueError(f"tool.yaml: timeout is 1 to {most} seconds")
    run = d.get("run", "run")
    if run not in files:
        raise ValueError(f"tool.yaml: no program {run!r} in the folder")
    inputs = d.get("inputs") or {}
    if not isinstance(inputs, dict):
        raise ValueError("tool.yaml: inputs is a mapping")
    for key, rule in inputs.items():
        if not isinstance(key, str) or not INPUT.fullmatch(key) or not isinstance(rule, dict) or rule.get("type") not in TYPES \
                or set(rule)-{"type", "default", "desc", "min", "max", "choices"}:
            raise ValueError(f"tool.yaml: input {key!r}: {{type: {'|'.join(TYPES)}, default, desc, min, max, choices}}")
        if "default" in rule:
            _value(key, rule, rule["default"])
    grade = "heavy" if set(lists["needs"]) & set(HEAVY_NEEDS) else d["grade"]
    return Spec(name, " ".join(d["purpose"].split()), " ".join(d.get("outputs", "").split()), grade, d["grade"], lists["needs"], lists["roles"], lists["platforms"], timeout, run, inputs)


def _open(name):
    """(folder, files, spec, hash) of a tool that is there and well formed; ValueError."""
    where = folder(name)
    if where is None:
        raise ValueError(f"no tool {str(name)[:60]!r}")
    files = read(where)
    return where, files, parse(name, files), _hash(files)


# -- approval ---------------------------------------------------------------------------------------------------------

def _approval(name):
    if not lucy_store.path().is_file():
        return {}
    with lucy_store.connect() as db:
        row = db.execute("SELECT value FROM meta WHERE key=?", (APPROVED+name,)).fetchone()
    try:
        got = json.loads(row[0]) if row else {}
    except ValueError:
        got = {}
    return got if isinstance(got, dict) else {}


def _approved(name, found):
    return bool(found) and (BUILTIN.get(name) == found or _approval(name).get("hash") == found)


def _door(by):
    import lucytop.plane.chat as lucy_chat
    if by not in DOORS:
        raise ValueError(f"a tool is approved by the owner (from {' or '.join(DOORS)}), not {by!r}")
    if lucy_chat.in_voice_pane():
        raise ValueError("a tool is approved by the owner: refused inside a voice's pane")


def _taken(name):
    import lucytop.llm.tools as lucy_tools
    if name in lucy_tools.CATALOG:
        raise ValueError(f"{name} is already one of LucyTop's catalog tools: pick another name")


def approve(name, *, by, seen=None):
    """The owner approves a tool's folder as it is (seen: the hash they were shown; another one is refused)."""
    _door(by)
    _, _, spec, found = _open(name)
    _taken(name)
    if seen is not None and seen != found:
        raise ValueError(f"{name} changed while you were reading it: look again")
    with lucy_store.connect() as db:
        with db:
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (APPROVED+name, json.dumps({"hash": found, "at": time.time(), "by": by})))
            _journal(db, "owner", "approval", f"approved tool {name} ({spec.grade}) h:{found[:12]}", name)
            lucy_store.publish(db, "knowledge.reindex", "control", {"name": "lucytop"}, commit=False)   # found by meaning
    return spec


def revoke(name, *, by):
    _door(by)
    if name in BUILTIN and BUILTIN[name] == digest(folder(name)):
        raise ValueError(f"{name} is LucyTop's own and unchanged: nothing to revoke")
    with lucy_store.connect() as db:
        with db:
            gone = db.execute("DELETE FROM meta WHERE key=?", (APPROVED+name,)).rowcount
            if gone:
                _journal(db, "owner", "approval", f"revoked tool {name}", name)
    if not gone:
        raise ValueError(f"{name} wasn't approved")


def load(name) -> Spec | None:
    """An approved tool's spec, or None (missing, broken, changed, not approved, not for this platform)."""
    try:
        _, _, spec, found = _open(name)
    except (ValueError, OSError):
        return None
    return spec if _approved(name, found) and sys.platform in spec.platforms else None


def listing():
    """[(name, spec or None, state)] of every tool there is; state: built in, approved, changed, waiting, or what is wrong."""
    root = lucy_config.data_dir()/"tools"
    names = {*BUILTIN, *(p.name for p in root.iterdir() if p.is_dir() and NAME.fullmatch(p.name))} if root.is_dir() else set(BUILTIN)
    out = []
    for name in sorted(names):
        try:
            _, _, spec, found = _open(name)
        except (ValueError, OSError) as exc:
            out.append((name, None, f"broken: {exc}"))
            continue
        out.append((name, spec, "built in" if BUILTIN.get(name) == found else "approved" if _approved(name, found) else
                    "changed since you approved it" if name in BUILTIN or _approval(name) else "waiting for your approval"))
    return out


def catalog(name):
    """An approved folder tool as a catalog entry (llm/tools.py Tool), or None: CATALOG.get's fallback."""
    spec = load(name)
    if spec is None:
        return None
    import inspect
    import lucytop.llm.tools as lucy_tools
    kinds = {"text": str, "path": str, "int": int, "float": float, "bool": bool}

    def fn(**kwargs):
        return run(name, kwargs, by="task")
    fn.__name__, fn.__doc__ = name.replace("-", "_"), describe(spec)
    order = sorted(spec.inputs.items(), key=lambda kv: "default" in kv[1])
    fn.__signature__ = inspect.Signature([inspect.Parameter(
        k.replace("-", "_"), inspect.Parameter.KEYWORD_ONLY, annotation=kinds[r["type"]],
        default=r.get("default", inspect.Parameter.empty)) for k, r in order], return_annotation=str)
    fn.__annotations__ = {k.replace("-", "_"): kinds[r["type"]] for k, r in order} | {"return": str}
    return lucy_tools.Tool(name, spec.purpose, spec.grade, frozenset(spec.roles), fn)


def entries():
    """Every approved folder tool as a catalog entry, by name (what the library and facts() describe)."""
    return {name: tool for name, _, state in listing() if state in ("approved", "built in") and (tool := catalog(name))}


def describe(spec):
    """One tool in a line: its name, grade, inputs and purpose."""
    ins = ", ".join(k+(f"={r['default']}" if "default" in r else "")+(f" ({r['desc']})" if r.get("desc") else "") for k, r in spec.inputs.items())
    return f"{spec.name} [{spec.grade}] ({ins}): {spec.purpose}"+(f" → {spec.outputs}" if spec.outputs else "")


# -- running ----------------------------------------------------------------------------------------------------------

def _value(key, rule, value):
    """value as its declared type (ValueError); a path's ~ expanded, text masked."""
    kind = rule["type"]
    if kind == "bool":
        if str(value).strip().lower() not in ("true", "false", "yes", "no", "1", "0"):
            raise ValueError(f"{key}: true or false")
        got = str(value).strip().lower() in ("true", "yes", "1")
    elif kind in ("int", "float"):
        try:
            got = int(str(value)) if kind == "int" else float(str(value))
        except ValueError:
            raise ValueError(f"{key}: expected {'a whole number' if kind == 'int' else 'a number'}") from None
        if not rule.get("min", got) <= got <= rule.get("max", got):
            raise ValueError(f"{key}: from {rule.get('min', 'any')} to {rule.get('max', 'any')}")
    else:
        if not isinstance(value, (str, int, float)) or "\0" in str(value) or len(str(value)) > 10000:
            raise ValueError(f"{key}: expected text")
        got = lucy_store.mask_text(str(value))[0]
        got = os.path.expanduser(got) if kind == "path" else got
    if rule.get("choices") and got not in rule["choices"]:
        raise ValueError(f"{key}: one of {', '.join(map(str, rule['choices']))}")
    return got


def _argv(spec, args):
    args = {(k if k in spec.inputs else str(k).replace("_", "-")): v for k, v in dict(args or {}).items()}
    if set(args)-set(spec.inputs):
        raise ValueError("no input "+", ".join(sorted(set(args)-set(spec.inputs)))+f" (it takes: {', '.join(spec.inputs) or 'none'})")
    out = []
    for key, rule in spec.inputs.items():
        if key not in args and "default" not in rule:
            raise ValueError(f"{key} is required")
        got = _value(key, rule, args.get(key, rule.get("default")))
        if rule["type"] == "bool":
            out += ["--"+key] if got else []
        else:
            out += ["--"+key, str(got)]
    return out


def _journal(db, by, kind, text, name):
    import lucytop.plane.journal as lucy_journal
    pane = os.environ.get("LUCY_PANE") or None
    lucy_journal.record_now(db, SOURCE.get(by, "task"), kind, text, refs={"folder_tool": name, "by": by, **({"pane": pane} if pane else {})})


def _bounded(argv, cwd, env, seconds):
    """(output bytes, exit code or None past seconds). The whole process group is killed at the end either way."""
    cap, out, code = int(lucy_config.get("tools.output_kb"))*1024, bytearray(), None
    proc = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            start_new_session=True)
    deadline, fd = time.monotonic()+seconds, proc.stdout.fileno()
    try:
        done = False
        while not done and (left := deadline-time.monotonic()) > 0:
            exited = proc.poll() is not None
            if select.select([fd], [], [], 0 if exited else min(left, .05))[0]:
                data = os.read(fd, 65536)
                done = not data
                out += data[:max(0, cap-len(out))]   # past the cap it is read and dropped: the tool isn't stalled
            else:
                done = exited   # a child it left behind may still hold the pipe
        if done:
            with contextlib.suppress(subprocess.TimeoutExpired):
                code = proc.wait(timeout=max(.01, deadline-time.monotonic()))
    finally:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, signal.SIGKILL)
        proc.stdout.close()
        with contextlib.suppress(subprocess.TimeoutExpired):
            proc.wait(timeout=2)
    return bytes(out), code


def _keep(name, text, made):
    """Keep one run's output and files under artifacts/; the oldest past tools.keep_runs go. Its folder."""
    root = lucy_config.private_folder(lucy_config.data_dir()/"artifacts"/name)
    where = lucy_config.private_folder(root/f"{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(3)}")
    for p in sorted(made.iterdir()):
        if not p.is_symlink():
            shutil.move(str(p), where/p.name)
    with open(os.open(where/"output.txt", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        f.write(text)
    for old in sorted(p for p in root.iterdir() if p.is_dir())[:-max(1, int(lucy_config.get("tools.keep_runs")))]:
        shutil.rmtree(old, ignore_errors=True)
    return where


def run(name, args=None, *, by="owner") -> str:
    """Run an approved tool and return its masked output, or "Error: ..." (it never raises). by: lucy, luke, task or owner."""
    try:
        where, files, spec, found = _open(name)
        if not _approved(name, found):
            return (f"Error: {name} changed since you approved it: look again with --tools approve {name}" if name in BUILTIN or _approval(name)
                    else f"Error: {name} is waiting for the owner's approval (--tools approve {name})")
        if sys.platform not in spec.platforms:
            return f"Error: {name} doesn't run on {sys.platform}"
        if by != "owner" and by not in spec.roles:
            return f"Error: {name} is not a {by} tool"
        argv = _argv(spec, args)
    except (ValueError, OSError) as exc:
        return f"Error: {exc}"
    scratch, began, kept = Path(tempfile.mkdtemp(prefix="lucytop-tool-")), time.monotonic(), None   # 0700
    try:
        for part in ("tool", "work", "out"):
            (scratch/part).mkdir(mode=0o700)
        for rel, (data, runs) in files.items():   # the very bytes whose hash was checked
            path = scratch/"tool"/rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            path.chmod(0o700 if runs or rel == spec.run else 0o600)
        env = {k: v for k, v in os.environ.items() if k in KEEP_ENV}
        env.update(TMPDIR=str(scratch/"work"), LUCYTOP_OUT=str(scratch/"out"), LUCY_PANE="tool")
        out, code = _bounded([str(scratch/"tool"/spec.run), *argv], scratch/"work", env, spec.timeout)
        text = lucy_store.mask_text(out.decode("utf-8", "replace"))[0].rstrip().lstrip("\n")
        made = any((scratch/"out").iterdir())
        kept = _keep(name, text, scratch/"out")
        ended = "ok" if code == 0 else f"timed out after {spec.timeout} s and was stopped" if code is None else f"failed (exit {code})"
        if made:
            text += f"\n(files: {kept})"
        result = text if code == 0 else f"Error: {name} {ended}"+(f"\n{text}" if text else "")
    except OSError as exc:
        ended = f"failed ({type(exc).__name__}: {exc})"
        result = f"Error: {name} {ended}"
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    shown = lucy_store.mask_text(" ".join(argv))[0][:200]
    with contextlib.suppress(Exception):   # the run is over: a busy store never hides its result
        with lucy_store.connect() as db:
            with db:
                _journal(db, by, "action" if ended == "ok" else "error",
                         f"tool {name} {shown} → {ended}, {time.monotonic()-began:.1f} s", name)
            if spec.grade == "heavy" and by in ("lucy", "luke", "owner"):   # a heavy act is an action row: the owner allowed this call
                import lucytop.plane.actions as lucy_actions
                lucy_actions.record_decided(db, "tool", f"{name} {shown}".strip()[:120], "spends", by, {"tool": name, "args": argv},
                                            "cli" if by == "owner" else "lucy-prompt", ended == "ok")
    return result


def owner_act(name, args):
    """An API owner's catalog act. Heavy tools wait in the existing Decisions queue."""
    from lucytop.llm import tools
    from lucytop.plane import actions, turns
    from lucytop.storage import message
    import inspect
    if name in ("approve", "reject", "pause", "forget", "pin", "setting", "dashboard_confirm"):
        raise ValueError("use the dedicated owner operation")
    tool = tools.CATALOG.get(name)
    if tool is None or tool.grade == "command":
        raise ValueError("an act must name a catalog tool, not an arbitrary command")
    inspect.signature(tool.fn).bind(**args)
    where = folder(name)
    fingerprint = digest(where) if where else None
    with lucy_store.connect() as db:
        ask = lucy_store.publish(db, "act", "owner", {"tile":name, "button":"run", "target":json.dumps(args)}, src="owner:cli")
        if tool.grade == "heavy":
            with message.work(ask):
                id = actions.propose(db, "tool", f"run {name}", "spends", "owner",
                                     {"tool":name, "args":args, "api_act":True, "tool_hash":fingerprint})
            return {"decision":id}
    result = turns.called(name, args, lambda:tools.cap(tool.fn(**args)), src="owner:cli", lead=lambda db:ask)
    with lucy_store.connect() as db:
        lucy_store.publish(db, "exec.out", "tools:act", {"action":name, "ok":not result.startswith("Error:"),
                           "before":{"args":args}, "after":{"result":result}}, cause=ask)
        lucy_store.want_now(db, lucy_store.local_host())
        _journal(db, "owner", "action", f"owner act {name}: {result[:200]}", name)
    return {"result":result}


def carry_act(db, action):
    from lucytop.llm import tools
    from lucytop.plane import actions, turns
    from lucytop.storage import message
    p = action.payload
    if action.source != "owner" or p.get("api_act") is not True:
        return
    def check(current):
        if current.args_hash != actions.digest(current.payload):
            return "arguments changed since approval"
        tool, where = tools.CATALOG.get(p["tool"]), folder(p["tool"])
        if tool is None or tool.grade == "command" or (digest(where) if where else None) != p.get("tool_hash"):
            return "tool changed since the Decision"
    if not actions.start(db, action.id, check=check):
        return
    try:
        tool = tools.CATALOG.get(p["tool"])
        result = turns.called(p["tool"], p["args"], lambda:tools.cap(tool.fn(**p["args"])), src="tasks:tools",
                              lead=lambda db:message.about(db, f"action:{action.id}", ("action.*",)))
        ok = not result.startswith("Error:")
    except Exception as exc:
        result, ok = str(exc), False
    lucy_store.publish(db, "exec.out", "tools:act", {"action":str(action.id), "ok":ok,
                       "before":{"tool":p["tool"], "args":p["args"]}, "after":{"result":result}},
                       cause=message.about(db, f"action:{action.id}", ("action.*",)))
    actions.finish(db, action.id, ok, note=lucy_store.mask_text(result)[0][:500])
    _journal(db, "owner", "action", f"owner act {p['tool']}: {result[:200]}", p["tool"])
    lucy_store.want_now(db, lucy_store.local_host())


def serve(stop):
    from lucytop.plane import actions, pause
    while not stop.is_set():
        with lucy_store.connect() as db:
            if not pause.state(db):
                for action in actions.listing(db, states=("approved",), kinds=("tool",)):
                    carry_act(db, action)
        stop.wait(.2)


def recorded(name):
    """Problems found by a tool's recorded runs (test/*.yaml: inputs, expect [texts in the output], fails): [] when all pass."""
    where, why = folder(name), []
    cases = sorted((where/"test").glob("*.yaml")) if where else []
    for path in cases:
        case = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        got = run(name, case.get("inputs"))
        if got.startswith("Error") != bool(case.get("fails")) or any(str(x) not in got for x in case.get("expect") or ()):
            why.append(f"{path.name}: {got[:300]}")
    return why if cases else ["no recorded run in test/"]


def forget(needles):
    """The owner's forget (knowledge/erase.py): a kept run whose files hold one of needles is deleted whole."""
    root, want = lucy_config.data_dir()/"artifacts", [n.encode() for n in needles]
    for kept in root.glob("*/*") if root.is_dir() else ():
        if any(n in p.read_bytes() for p in kept.rglob("*") if p.is_file() and not p.is_symlink() for n in want):
            shutil.rmtree(kept)


# -- a voice's draft --------------------------------------------------------------------------------------------------

def _draft(name, files):
    """A draft's files as read() gives them, checked as a folder would be."""
    if not isinstance(name, str) or not NAME.fullmatch(name) or name in BUILTIN:
        raise ValueError("a tool's name is lowercase letters, digits, - and _, and not a built-in's")
    _taken(name)
    if not isinstance(files, dict) or not 0 < len(files) <= MAX_FILES or not all(isinstance(v, str) for v in files.values()):
        raise ValueError("files maps each file's path to its text")
    for rel in files:
        parts = str(rel).split("/")
        if not all(re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9._-]*", p) and p not in SKIP for p in parts):
            raise ValueError(f"{str(rel)[:80]!r}: a plain relative path")
    if sum(len(v.encode()) for v in files.values()) > int(lucy_config.get("tools.draft_kb"))*1024:
        raise ValueError(f"a draft is at most {lucy_config.get('tools.draft_kb')} KB")
    if any(_plain(v) != v for v in files.values()):
        raise ValueError("a file holds control or invisible characters: the owner couldn't read what would run")
    if lucy_store.mask_lines(files) != files:
        raise ValueError("a file holds something that looks like a secret: leave it out")
    out = {rel: (text.encode(), False) for rel, text in files.items()}
    spec = parse(name, out)
    out[spec.run] = (out[spec.run][0], True)
    return out, spec


def _now(name):
    where = lucy_config.data_dir()/"tools"/name
    return digest(where) if where.is_dir() else ""


def propose(name, files, why, by) -> int:
    """File a voice's new or changed tool as a newtool Decision (nothing is written or run); its id."""
    import lucytop.plane.actions as lucy_actions
    _, spec = _draft(name, files)
    with lucy_store.connect() as db:
        return lucy_actions.propose(db, "newtool", f"{'change' if _now(name) else 'new'} tool {name} ({spec.grade}): {spec.purpose}"[:200], "safe", by,
                                    {"folder": name, "files": files, "why": str(why or "")[:500]}, target_base=_now(name))


def stale(a):
    """Why a newtool Decision can't be carried out any more, or None: the tool's folder moved since."""
    return "the tool changed since this was proposed" if _now(a.payload.get("folder", "")) != (a.target_base or "") else None


def carry(a, by):
    """The owner approved a newtool Decision: write the folder (the one before kept in tools/.before) and approve it."""
    name = a.payload["folder"]
    files, _ = _draft(name, a.payload["files"])
    root = personal()
    new = Path(tempfile.mkdtemp(prefix=".new-", dir=root))
    try:
        for rel, (data, runs) in files.items():
            (new/rel).parent.mkdir(parents=True, exist_ok=True)
            (new/rel).write_bytes(data)
            (new/rel).chmod(0o700 if runs else 0o600)
        if (root/name).exists():
            old = lucy_config.private_folder(root/".before"/name)/time.strftime("%Y%m%d-%H%M%S")
            os.rename(root/name, old.with_name(old.name+"-"+secrets.token_hex(2)))
        os.rename(new, root/name)
    finally:
        shutil.rmtree(new, ignore_errors=True)
    spec = approve(name, by="control" if by not in DOORS else by, seen=_hash(files))
    return f"{name} is approved ({spec.grade}): run it with --tool {name}"


# -- command line -----------------------------------------------------------------------------------------------------

def new(name):
    """A tool's folder from the template (config/data/tools/template), waiting for the owner's approval."""
    if not NAME.fullmatch(name) or name in BUILTIN:
        raise ValueError("a tool's name is lowercase letters, digits, - and _, and not a built-in's")
    _taken(name)
    where = personal()/name
    if where.exists():
        raise ValueError(f"{where} is already there")
    source = lucy_config.ROOT/"config"/"data"/"tools"/"template"
    for rel, (data, runs) in read(source).items():
        path = where/rel
        lucy_config.private_folder(path.parent)
        path.write_text(string.Template(data.decode("utf-8")).safe_substitute(name=name), encoding="utf-8")
        path.chmod(0o700 if runs else 0o600)
    return where


def card(name):
    """(what the owner reads before approving, the hash of exactly that): the contract, then every file."""
    _, files, spec, found = _open(name)
    _taken(name)
    grade = spec.grade+("" if spec.grade == spec.asked else f" (it says {spec.asked}, but it needs {', '.join(spec.needs)})")
    out = [describe(spec), f"grade: {grade} · needs: {', '.join(spec.needs) or 'nothing it declares'} · for: {', '.join(spec.roles)} · "
                           f"stopped after {spec.timeout} s"]
    for rel, (data, runs) in files.items():
        out += ["", f"── {rel}{' (runs)' if runs or rel == spec.run else ''} · {len(data)} bytes"]
        out += [_plain(data.decode("utf-8"))] if b"\0" not in data and _text(data) else ["(not text)"]
    return "\n".join(out), found


def _plain(text):
    """text with what a terminal would act on or not show (escapes, direction and zero-width marks) written out, so what
    the owner reads is what runs."""
    return "".join(c if c in "\n\t" or unicodedata.category(c) not in ("Cc", "Cf") else f"\\u{ord(c):04x}" for c in text)


def _text(data):
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


def add_flags(parser):
    parser.add_argument("--tools", nargs="+", metavar="CMD", help="Your tools: "+USAGE.removeprefix("--tools "))
    parser.add_argument("--tool", nargs="+", metavar=("NAME", "INPUT=VALUE"), help="Run one approved tool")


def wanted(args):
    return bool(getattr(args, "tools", None) or getattr(args, "tool", None))


def run_cli(args, out=None):
    return main(args.tools, out) if args.tools else run_main(args.tool, out)


def run_main(words, out=None):
    """--tool NAME INPUT=VALUE ...: the owner's own run. Exit 0, or 1 when it failed."""
    import lucytop.plane.chat as lucy_chat
    out = out or sys.stdout
    if lucy_chat.in_voice_pane():
        print("--tool is the owner's: a voice uses tool_run", file=out)
        return 2
    pairs = [w.partition("=") for w in words[1:]]
    if any(not eq for _, eq, _ in pairs):
        print("inputs are written NAME=VALUE", file=out)
        return 2
    got = run(words[0], {k: v for k, _, v in pairs})
    print(got, file=out)
    return int(got.startswith("Error"))


def main(words, out=None, ask=None):
    out, cmd, rest = out or sys.stdout, words[0], words[1:]
    say = lambda text: print(text, file=out, flush=True)
    try:
        if cmd == "list" and not rest:
            for name, spec, state in listing():
                say(f"{name:20} {spec.grade if spec else '-':6} {state:30} {spec.purpose if spec else ''}".rstrip())
        elif cmd == "new" and len(rest) == 1:
            say(f"made {new(rest[0])}\nedit it, then: lucytop.py --tools approve {rest[0]}")
        elif cmd == "show" and len(rest) == 1:
            say(card(rest[0])[0])
        elif cmd == "approve" and len(rest) == 1:
            _door("cli")
            text, seen = card(rest[0])
            say(text)
            try:
                answer = (ask or input)(f"\n⚠ Approve {rest[0]} as it is above? y/n? ")
            except EOFError:
                answer = ""
            if str(answer).strip().lower() not in ("y", "yes"):
                say("not approved")
                return 0
            approve(rest[0], by="cli", seen=seen)
            say(f"approved: lucytop.py --tool {rest[0]}")
        elif cmd == "test" and len(rest) == 1:
            _door("cli")
            why = recorded(rest[0])
            say("\n".join(why) or "its recorded runs pass")
            return int(bool(why))
        elif cmd == "revoke" and len(rest) == 1:
            revoke(rest[0], by="cli")
            say(f"{rest[0]} won't run until you approve it again")
        else:
            say("usage: "+USAGE)
            return 2
    except (ValueError, OSError) as exc:
        say(f"refused: {exc}")
        return 2
    return 0
