"""Login service for the collector: a per-user LaunchAgent (macOS) or systemd user unit (Linux).

Runs as the user, never root. Nothing secret is written: the definition holds the command, HOME and PATH, and the isolation a scratch copy was
installed with (LUCYTOP_SOCKET, LUCYTOP_COLLECTOR_LABEL, XDG_DATA_HOME), so its collector never reaches the live session."""
import os
import plistlib
import pwd
import re
import shlex
import sqlite3
import subprocess
import sys
from pathlib import Path

import lucytop.core.config as lucy_config
import lucytop.plane.store as store
from lucytop.lazy.baseline import private

REPO = Path(__file__).resolve().parents[3]   # the checkout: the plist runs its root lucytop.py


def label():
    value = os.environ.get("LUCYTOP_COLLECTOR_LABEL") or str(lucy_config.get("collector.label"))
    if not re.fullmatch(r"[A-Za-z0-9._-]+", value) or value in (".", ".."):
        raise ValueError(f"Invalid collector label: {value!r}")
    return value


def argv(scope="service", python=None):
    """python: the interpreter the service runs (the installer passes its private environment's)."""
    launch = [python or sys.executable, str(REPO/"lucytop.py")]
    return launch + (["--daemon", "run"] if scope == "service" else ["--collector", "run", "--scope", scope])


def _home():
    return Path(os.path.expanduser("~"))


def log_path():
    return lucy_config.data_dir()/"collector.log"


def marker():
    return lucy_config.data_dir()/"collector.off"


def disabled():
    return marker().exists()


def set_disabled(flag):
    if flag:
        lucy_config.private_folder(marker().parent)
        private(marker())
    else:
        marker().unlink(missing_ok=True)


ISOLATION = ("LUCYTOP_SOCKET", "LUCYTOP_COLLECTOR_LABEL", "XDG_DATA_HOME")   # carried into the service environment


def _env():
    env = {"HOME": str(_home())}
    if os.environ.get("PATH"):  # taken from the installing shell so tmux and swiftc stay reachable
        env["PATH"] = os.environ["PATH"]
    for name in ISOLATION:   # a test-label copy's collector keeps the copy's socket, label and data folder
        if os.environ.get(name):
            env[name] = os.environ[name]
    if label() != str(lucy_config.get("collector.label")):
        env["LUCYTOP_COLLECTOR_LABEL"] = label()
    return env


def launch_agent(label, argv, log):
    return plistlib.dumps({
        "Label": label,
        "ProgramArguments": list(argv),
        "RunAtLoad": True,
        "KeepAlive": True,
        "ProcessType": "Background",
        "Nice": 10,
        "StandardOutPath": str(log),
        "StandardErrorPath": str(log),
        "EnvironmentVariables": _env(),
    })


def systemd_unit(argv, log):
    env = "\n".join(f'Environment="{k}={v}"' for k, v in _env().items())
    command = " ".join('"' + a.replace('"', '\\"') + '"' for a in argv)
    return (
        "[Unit]\nDescription=LucyTop collector\n\n"
        f"[Service]\nExecStart={command}\nRestart=always\nNice=10\n{env}\n"
        f"StandardOutput=append:{log}\nStandardError=append:{log}\n\n"
        "[Install]\nWantedBy=default.target\n"
    )


def _mac(platform):
    return platform == "darwin"


def _file(platform):
    if _mac(platform):
        return _home()/"Library/LaunchAgents"/f"{label()}.plist"
    return _home()/".config/systemd/user"/f"{label()}.service"


def unit_path(platform=sys.platform):
    """The LaunchAgent plist or systemd user unit file for the current label."""
    return _file(platform)


def _domain():
    return f"gui/{os.getuid()}"


def timed_run(cmd, **kw):
    """subprocess.run with collector.call_timeout; a hung launchctl reads as a failure instead of freezing LucyTop."""
    try:
        return subprocess.run(cmd, timeout=float(lucy_config.get("collector.call_timeout")), **kw)
    except subprocess.TimeoutExpired:
        got = subprocess.CompletedProcess(cmd, 124, "", f"{cmd[0]} timed out")
        got.timed_out = True  # status() reads this as "unknown", never as "not loaded"
        return got


def _try(run, cmd):
    try:
        return run(cmd, capture_output=True, text=True)
    except OSError:
        return None


def _failure(got, what):
    """None when the command worked, else a short reason."""
    if got is not None and got.returncode == 0:
        return None
    detail = ((got.stderr or got.stdout or "").strip().splitlines() or [""])[-1][:200] if got is not None else "command not found"
    return f"{what} failed: {detail}".rstrip(": ")


def refusal():
    """None, or why launchctl/systemctl changes are refused: launchd's gui/<uid> domain and the systemd user manager are
    per uid, not per HOME, so the default (non-test) label is only changed from the login HOME. A scratch HOME without
    LUCYTOP_COLLECTOR_LABEL would otherwise boot out or replace the owner's real service."""
    if label() != str(lucy_config.get("collector.label")):
        return None
    try:
        login = pwd.getpwuid(os.getuid()).pw_dir
    except KeyError:
        login = ""
    if login and os.path.realpath(_home()) == os.path.realpath(login):
        return None
    return "Failed: refusing to change the default collector service from a non-login HOME"


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    private(path)


def program(platform=sys.platform):
    """The command (argv list) the service file on disk runs, or None when there is none or it cannot be read."""
    path = _file(platform)
    try:
        if _mac(platform):
            got = plistlib.loads(path.read_bytes()).get("ProgramArguments")
            return [str(a) for a in got] if isinstance(got, list) and got else None
        for line in path.read_text(errors="replace").splitlines():
            if line.startswith("ExecStart="):
                return shlex.split(line[len("ExecStart="):]) or None
    except (OSError, ValueError, plistlib.InvalidFileException):
        return None
    return None


def install(run=None, platform=sys.platform, python=None, command=None):
    """command: the whole argv to run instead of argv("service", python) (uninstall restoring the owner's own)."""
    if refusal():
        return refusal()
    run = run or timed_run
    lucy_config.private_folder(lucy_config.data_dir())
    path, log = _file(platform), log_path()
    private(log)   # launchd/systemd append to it; created here it stays 0600 (they would create it 0644)
    if _mac(platform):
        if path.exists():   # re-install replaces a loaded copy; a fresh install never boots out anything
            _try(run, ["launchctl", "bootout", f"{_domain()}/{label()}"])
        _write(path, launch_agent(label(), command or argv("service", python), log))
        bad = _failure(_try(run, ["launchctl", "bootstrap", _domain(), str(path)]), "launchctl bootstrap")
    elif platform.startswith("linux"):
        _write(path, systemd_unit(command or argv("service", python), log).encode())
        bad = (_failure(_try(run, ["systemctl", "--user", "daemon-reload"]), "systemctl daemon-reload")
               or _failure(_try(run, ["systemctl", "--user", "enable", "--now", f"{label()}.service"]), "systemctl enable"))
    else:
        return f"Failed: collector service is not supported on {platform}"
    return f"Failed: wrote {path} but {bad}" if bad else f"Installed {path}"


def restart(run=None, platform=sys.platform, python=None, sleep=None):
    """Restart the installed collector service on new code (upgrade). macOS: `launchctl kickstart -k` when the plist
    is unchanged; a changed plist is booted out, waited for (bounded by collector.call_timeout) and bootstrapped.
    Linux: rewrite the unit when it changed, daemon-reload, enable, `systemctl --user restart`. Every call bounded."""
    import time
    if refusal():
        return refusal()
    run, sleep = run or timed_run, sleep or time.sleep
    path, log = _file(platform), log_path()
    if _mac(platform):
        target = f"{_domain()}/{label()}"
        data = launch_agent(label(), argv("service", python), log)
        if path.exists() and path.read_bytes() == data:
            if not _failure(_try(run, ["launchctl", "kickstart", "-k", target]), "launchctl kickstart"):
                return f"Restarted {label()}"
        if path.exists():
            _try(run, ["launchctl", "bootout", target])
        deadline = time.monotonic()+float(lucy_config.get("collector.call_timeout"))
        while time.monotonic() < deadline:   # bootout returns before the job is gone; bootstrap too soon fails
            got = _try(run, ["launchctl", "print", target])
            if got is None or got.returncode != 0:
                break
            sleep(0.2)
        private(log)
        _write(path, data)
        bad = _failure(_try(run, ["launchctl", "bootstrap", _domain(), str(path)]), "launchctl bootstrap")
        return f"Failed: wrote {path} but {bad}" if bad else f"Restarted {label()} ({path} updated)"
    if platform.startswith("linux"):
        unit = f"{label()}.service"
        data = systemd_unit(argv("service", python), log).encode()
        if not path.exists() or path.read_bytes() != data:
            private(log)
            _write(path, data)
        bad = (_failure(_try(run, ["systemctl", "--user", "daemon-reload"]), "systemctl daemon-reload")
               or _failure(_try(run, ["systemctl", "--user", "enable", unit]), "systemctl enable")
               or _failure(_try(run, ["systemctl", "--user", "restart", unit]), "systemctl restart"))
        return f"Failed: {bad}" if bad else f"Restarted {unit}"
    return f"Failed: collector service is not supported on {platform}"


def remove(run=None, platform=sys.platform):
    if refusal():
        return refusal()
    run = run or timed_run
    path = _file(platform)
    if _mac(platform):
        _try(run, ["launchctl", "bootout", f"{_domain()}/{label()}"])
    elif platform.startswith("linux"):
        _try(run, ["systemctl", "--user", "disable", "--now", f"{label()}.service"])
    else:
        return f"Collector service is not supported on {platform}"
    existed = path.exists()
    path.unlink(missing_ok=True)
    if not _mac(platform):
        _try(run, ["systemctl", "--user", "daemon-reload"])
    return f"Removed {path}" if existed else "Nothing to remove"


def status(run=None, platform=sys.platform, loaded=None):
    """loaded: a known loaded state to reuse instead of asking launchctl/systemctl again.
    unknown: the launchctl/systemctl call timed out, so loaded (False) is not known."""
    run, path = run or timed_run, _file(platform)
    unknown = False
    if loaded is None:
        if _mac(platform):
            got = _try(run, ["launchctl", "print", f"{_domain()}/{label()}"])
        elif platform.startswith("linux"):
            got = _try(run, ["systemctl", "--user", "is-active", f"{label()}.service"])
        else:
            got = None
        loaded = got is not None and got.returncode == 0
        unknown = bool(getattr(got, "timed_out", False))
    beat_age, alive = None, False
    try:
        with store.connect() as db:
            host = store.local_host()
            row = db.execute("SELECT MAX(at) FROM heartbeat WHERE host=? AND scope IN ('all','service','interactive')", (host,)).fetchone()
            if row and row[0] is not None:
                import time
                beat_age = max(0.0, time.time()-row[0])
            alive = store.alive(db, host, float(lucy_config.get("collector.alive_age")), ("all", "service", "interactive"))
    except (OSError, sqlite3.Error):
        pass
    return {"installed": path.exists(), "loaded": loaded, "alive": alive, "beat_age": beat_age, "disabled": disabled(), "unknown": unknown}


def command(name):
    """Run a --collector on|off|status request and print the outcome."""
    if name == "on":
        set_disabled(False)
        message = install()
        print(message)
        return 1 if message.startswith("Failed") else 0
    elif name == "off":
        print(remove())
        set_disabled(True)
    else:
        for key, value in status().items():
            print(f"{key}: {value}")
    return 0
