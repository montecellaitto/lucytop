"""Stage 0 baseline: read-only measurements of today's discovery cost, Lazy checks and CPU."""
if __name__ == "__main__" and not __package__:
    # Run by path (a pane, a shim or a self-spawn): put src/ on sys.path in place of this folder, whose
    # module names would shadow others (lucy/mcp.py would hide the mcp SDK).
    import os as _os, sys as _sys
    _here = _os.path.dirname(_os.path.realpath(__file__))
    _sys.path[:] = [_p for _p in _sys.path if _os.path.realpath(_p or ".") != _here]
    _sys.path.insert(0, _os.path.dirname(_os.path.dirname(_here)))
import argparse
import json
import re
import sqlite3
import statistics
import subprocess
import sys
import time
from pathlib import Path

import lucytop.core.config as lucy_config

LOOK = {"snapshot", "inspect", "report", "layout", "read_pane", "lazy_feed"}
CHANGE = {"Edit", "Write", "MultiEdit", "NotebookEdit", "focus", "zoom", "dashboard_key", "dashboard_click",
          "dashboard_confirm", "restart_pane", "fix_layout", "lazy_request", "runbook_save"}
QUIET = re.compile(r"^(timeout \d+ )?(git|python3? -m pytest|pytest)\b")
MCP = "mcp__lucytop__"


def short(name):
    return name[len(MCP):] if name.startswith(MCP) else name


def is_change(name):
    return short(name) in CHANGE and (name.startswith(MCP) or "_" not in name)


def is_discovery(name, tool_input, project):
    if name.startswith(MCP):
        return short(name) in LOOK
    if name == "Bash":
        return not QUIET.match(str(tool_input.get("command", "")).strip())
    if name in ("Read", "Glob", "Grep"):
        target = str(tool_input.get("file_path") or tool_input.get("path") or project)
        return not (target == project or target.startswith(project.rstrip("/") + "/"))
    return False


def entries(path):
    for line in Path(path).read_text(errors="replace").splitlines():
        try:
            yield json.loads(line)
        except ValueError:
            continue


def turns(path, project):
    out, cur = [], None
    for e in entries(path):
        content = (e.get("message") or {}).get("content")
        if e.get("type") == "user":
            if isinstance(content, list) and any(b.get("type") == "tool_result" for b in content if isinstance(b, dict)):
                continue
            cur = {"at": str(e.get("timestamp", "")), "discovery": 0, "tools": 0, "open": True}
            out.append(cur)
        elif e.get("type") == "assistant" and cur and cur["open"] and isinstance(content, list):
            for b in content:
                if not (isinstance(b, dict) and b.get("type") == "tool_use") or not cur["open"]:
                    continue
                name, inp = b.get("name", ""), b.get("input") or {}
                cur["tools"] += 1
                if is_change(name):
                    cur["open"] = False
                elif is_discovery(name, inp, project):
                    cur["discovery"] += 1
    return [{k: t[k] for k in ("at", "discovery", "tools")} for t in out]


def lazy_checks(db):
    import lucytop.storage.db as lucy_db
    con = lucy_db.connect(db, "lazy", "ro")
    try:
        return [n for (n,) in con.execute(
            "SELECT (SELECT COUNT(*) FROM stages s WHERE s.request_id=r.id AND s.stage LIKE 'check.%') FROM requests r")]
    finally:
        con.close()


def lazy_claude_bytes(db):
    import lucytop.storage.db as lucy_db
    con = lucy_db.connect(db, "lazy", "ro")
    try:
        return [n for (n,) in con.execute("SELECT input_bytes FROM stages WHERE stage='claude' AND input_bytes IS NOT NULL")]
    finally:
        con.close()


def cpu_seconds(text):
    secs = 0.0
    for part in text.strip().split(":"):
        secs = secs*60 + float(part)
    return secs


def cpu_times(pattern, run):
    out = run(["ps", "-A", "-o", "pid=,time=,command="], capture_output=True, text=True).stdout
    found = {}
    for line in out.splitlines():
        bits = line.split(None, 2)
        if len(bits) == 3 and pattern in bits[2] and Path(bits[2].split()[0]).name != "tmux":
            try:
                found[bits[0]] = cpu_seconds(bits[1])
            except ValueError:
                pass
    return found


def cpu_percent(pattern, seconds, run=subprocess.run, sleep=time.sleep):
    first = cpu_times(pattern, run)
    t0 = time.monotonic()
    sleep(seconds)
    second = cpu_times(pattern, run)
    wall = seconds if sleep is not time.sleep else max(time.monotonic() - t0, 1e-9)
    return round(100*sum(max(0.0, t - first[p]) for p, t in second.items() if p in first)/wall, 1)


def processes(run):
    """{pid: (ppid, cpu seconds, command)} for every process."""
    found = {}
    for line in run(["ps", "-A", "-o", "pid=,ppid=,time=,command="], capture_output=True, text=True).stdout.splitlines():
        bits = line.split(None, 3)
        if len(bits) == 4:
            try:
                found[int(bits[0])] = (int(bits[1]), cpu_seconds(bits[2]), bits[3])
            except ValueError:
                pass
    return found


def descendants(procs, roots):
    keep, grew = set(roots) & set(procs), True
    while grew:
        more = {p for p, (pp, _, _) in procs.items() if pp in keep} - keep
        keep, grew = keep | more, bool(more)
    return keep


def socket_cpu(socket, pattern, seconds, collectors, run=subprocess.run, sleep=time.sleep):
    """CPU % of the pattern's panes under one tmux server, and of the given collector pids with their children."""
    got = run(["tmux", "-L", socket, "list-sessions", "-F", "#{pid}"], capture_output=True, text=True, timeout=5)
    server = int((got.stdout.split() or ["0"])[0]) if got.returncode == 0 else 0
    first = processes(run)
    panes = {p for p in descendants(first, [server]) if pattern in first[p][2] and Path(first[p][2].split()[0]).name != "tmux"}
    mine = descendants(first, [p for p in collectors if p in first and "--collector" in first[p][2]])
    t0 = time.monotonic()
    sleep(seconds)
    second = processes(run)
    wall = seconds if sleep is not time.sleep else max(time.monotonic() - t0, 1e-9)
    def pct(pids):
        return round(100*sum(max(0.0, second[p][1] - first[p][1]) for p in pids if p in second)/wall, 1)
    home, coll = pct(panes), pct(mine)
    return {"Dashboard+Rail": home, "Collector": coll, "Collector+Dashboard+Rail": round(home + coll, 1)}


def heartbeat_pids():
    import lucytop.plane.store as store
    try:
        with store.connect() as db:
            return [pid for (pid,) in db.execute("SELECT pid FROM heartbeat WHERE host=?", (store.local_host(),))]
    except (OSError, sqlite3.Error):
        return []


def find_transcript(session):
    here = str(Path(__file__).resolve().parents[3]).replace("/", "-")   # the checkout: Claude names its project by it
    home = Path.home()/".claude/projects"
    own = home/here/f"{session}.jsonl"
    if own.exists():
        return own
    return next(iter(sorted(home.glob(f"*/{session}.jsonl"))), None)


def project_of(path):
    for e in entries(path):
        if e.get("cwd"):
            return str(e["cwd"])
    return str(Path(__file__).resolve().parents[3])


def stat(label, values, unit=""):
    values = sorted(values)
    if not values:
        return f"{label}: n=0 (no data)"
    p90 = values[min(len(values) - 1, int(0.9*len(values)))]
    return f"{label}: median {statistics.median(values):g}{unit}  p90 {p90:g}{unit}  n={len(values)}"


def baseline(seconds=60, transcript=None, socket=None):
    data, lines = lucy_config.data_dir(), []
    try:
        path = Path(transcript) if transcript else find_transcript(json.loads((data/"claude_sessions.json").read_text())["C"])
        lines.append(stat("Lucy discovery calls per turn", [t["discovery"] for t in turns(path, project_of(path))]) if path
                     else "Lucy discovery calls per turn: no transcript found")
    except (OSError, KeyError, ValueError) as err:
        lines.append(f"Lucy discovery calls per turn: unavailable ({err})")
    db = data/"baseline.sqlite3"
    try:
        lines.append(stat("Lazy checks per request", lazy_checks(db)))
        lines.append(stat("Lazy claude input_bytes", lazy_claude_bytes(db), " B"))
    except sqlite3.Error as err:
        lines.append(f"Lazy checks per request: unavailable ({err})")
    if socket:
        for name, value in socket_cpu(socket, "--home", seconds, heartbeat_pids()).items():
            lines.append(f"{name} CPU over {seconds:g}s (socket {socket}): {value}%")
    else:
        lines.append(f"Home CPU over {seconds:g}s: {cpu_percent('--home', seconds)}%")
    try:
        lines.append(f"Machine.md size: {(data/'Machine.md').stat().st_size} B")
    except OSError:
        lines.append("Machine.md size: unavailable")
    return "\n".join(lines)


def main(argv=None):
    import lucytop.core.python as lucy_python
    lucy_python.ensure()
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("command", choices=["baseline"])
    ap.add_argument("--seconds", type=float, default=60)
    ap.add_argument("--transcript")
    ap.add_argument("--socket", help="count only panes under this tmux socket, plus this data folder's collectors")
    args = ap.parse_args(argv)
    print(baseline(args.seconds, args.transcript, args.socket))


if __name__ == "__main__":
    sys.exit(main())
