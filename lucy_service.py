"""Login service for the collector: a per-user LaunchAgent (macOS) or systemd user unit (Linux).

Runs as the user, never root. Nothing secret is written: the definition holds the command, HOME and PATH."""
import os
import plistlib
import subprocess
import sys
from pathlib import Path

import lucy_config
import lucy_store as store
from lazy_baseline import private

REPO = Path(__file__).resolve().parent


def label():
    return os.environ.get("LUCYTOP_COLLECTOR_LABEL") or str(lucy_config.get("collector.label"))


def argv(scope="service"):
    return [sys.executable, str(REPO/"lucytop.py"), "--collector", "run", "--scope", scope]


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
        marker().parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        private(marker())
    else:
        marker().unlink(missing_ok=True)


def _env():
    env = {"HOME": str(_home())}
    if os.environ.get("PATH"):  # taken from the installing shell so tmux and swiftc stay reachable
        env["PATH"] = os.environ["PATH"]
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


def _domain():
    return f"gui/{os.getuid()}"


def _try(run, cmd):
    try:
        return run(cmd, capture_output=True, text=True)
    except OSError:
        return None


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    private(path)


def install(run=subprocess.run, platform=sys.platform):
    lucy_config.data_dir().mkdir(mode=0o700, parents=True, exist_ok=True)
    path, log = _file(platform), log_path()
    if _mac(platform):
        _try(run, ["launchctl", "bootout", f"{_domain()}/{label()}"])  # re-install replaces a loaded copy
        _write(path, launch_agent(label(), argv("service"), log))
        _try(run, ["launchctl", "bootstrap", _domain(), str(path)])
    elif platform.startswith("linux"):
        _write(path, systemd_unit(argv("service"), log).encode())
        _try(run, ["systemctl", "--user", "daemon-reload"])
        _try(run, ["systemctl", "--user", "enable", "--now", f"{label()}.service"])
    else:
        return f"Collector service is not supported on {platform}"
    return f"Installed {path}"


def remove(run=subprocess.run, platform=sys.platform):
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


def status(run=subprocess.run, platform=sys.platform):
    path = _file(platform)
    if _mac(platform):
        got = _try(run, ["launchctl", "print", f"{_domain()}/{label()}"])
    elif platform.startswith("linux"):
        got = _try(run, ["systemctl", "--user", "is-active", f"{label()}.service"])
    else:
        got = None
    loaded = got is not None and got.returncode == 0
    beat_age, alive = None, False
    try:
        with store.connect() as db:
            host = store.local_host()
            row = db.execute("SELECT MAX(at) FROM heartbeat WHERE host=?", (host,)).fetchone()
            if row and row[0] is not None:
                import time
                beat_age = max(0.0, time.time()-row[0])
            alive = store.alive(db, host, float(lucy_config.get("collector.alive_age")))
    except (OSError, PermissionError):
        pass
    return {"installed": path.exists(), "loaded": loaded, "alive": alive, "beat_age": beat_age, "disabled": disabled()}


def command(name):
    """Run a --collector on|off|status request and print the outcome."""
    if name == "on":
        set_disabled(False)
        print(install())
    elif name == "off":
        print(remove())
        set_disabled(True)
    else:
        for key, value in status().items():
            print(f"{key}: {value}")
