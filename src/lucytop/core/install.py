"""lucytop.py --install | --upgrade | --uninstall: put LucyTop in place for this user, keep it current, take it away.

Every step is idempotent and prints one line: ✓ nothing to change, → changed (with --check: would change), ✗ failed.
Nothing here ever runs sudo: everything written lives in the user's home (data folder, private environment,
~/.local/bin links, LaunchAgent or systemd user unit). A package manager, a download, launchctl/systemctl or
--claude-access on run only after the owner's yes (--yes accepts the defaults, and the default for Claude Code access
is no). System package lines (apt, dnf, pacman, zypper) and `loginctl enable-linger` are printed, never run.
What install did is recorded in <data folder>/install.json, so --upgrade and --uninstall undo exactly that.
See docs/design/22_Proposal_Install.md."""
import concurrent.futures
import hashlib
import json
import os
import platform as _platform
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import tomllib
import urllib.parse
import urllib.request
from contextlib import closing
from pathlib import Path

import lucytop.core.config as lucy_config

REPO = lucy_config.ROOT
INSTALL_SH = REPO/"install.sh"
OK, CHANGED, FAILED = "✓", "→", "✗"
SWIFT = ("LucySensors.swift", "LucyApps.swift")
DATA = "config/data/install.yaml"
PROVIDERS = "config/data/llm_providers.yaml"


def setting(key):
    return lucy_config.get("install."+key)


def record_path():
    return lucy_config.data_dir()/"install.json"


def read_record():
    try:
        data = json.loads(record_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _bounded(argv, timeout=None, env=None, **_):
    """subprocess.run that never raises: 127 when the program is missing, 124 when it ran past timeout."""
    try:
        return subprocess.run([str(a) for a in argv], capture_output=True, text=True, errors="replace",
                              timeout=timeout or float(setting("verify_timeout")), env=env, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        got = subprocess.CompletedProcess(argv, 124, "", f"{Path(str(argv[0])).name} timed out")
        got.timed_out = True
        return got
    except OSError as exc:
        return subprocess.CompletedProcess(argv, 127, "", str(exc))


def _probe(argv, timeout=None, env=None, **_):
    """_bounded for --check's probes of programs that are not ours (claude, swiftc, tmux, a venv's Python): in its own
    process group, killed whole past timeout, so a child left holding the output pipe never stalls the check."""
    argv = [str(a) for a in argv]
    limit = timeout or float(setting("probe_timeout"))
    try:
        proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                errors="replace", env=env, start_new_session=True)
    except OSError as exc:
        return subprocess.CompletedProcess(argv, 127, "", str(exc))
    try:
        out, err = proc.communicate(timeout=limit)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
        try:
            proc.communicate(timeout=1)
        except subprocess.TimeoutExpired:
            pass   # something escaped the group and still holds a pipe: left behind, never waited for
        return subprocess.CompletedProcess(argv, 124, "", f"{Path(argv[0]).name} timed out")
    return subprocess.CompletedProcess(argv, proc.returncode, out, err)


TERMINAL = object()   # Ctx(answer=TERMINAL): ask on the terminal when there is one


class Ctx:
    """One installer run: platform, answers, output and the command runner (tests pass fakes)."""

    def __init__(self, yes=False, check=False, platform=None, run=None, out=None, answer=TERMINAL, wait=None):
        """answer: how to ask the owner (TERMINAL: input() when stdin is a terminal; None: nobody to ask)."""
        self.yes, self.check = yes, check
        self.platform = lucy_config_platform(platform)
        self.run = run or _bounded
        self.probe = run or _probe   # --check's version and import probes (tests pass one fake for both)
        self.out = out or (lambda line: print(line, flush=True))
        self.answer = (_input if sys.stdin and sys.stdin.isatty() else None) if answer is TERMINAL else answer
        self.wait = float(setting("heartbeat_wait")) if wait is None else wait
        self.failed = False

    @property
    def mac(self):
        return self.platform == "darwin"

    def ask(self, question, default):
        """The owner's yes or no. --check never acts; --yes takes the default; no terminal and no --yes is no."""
        if self.check:
            return False
        if self.yes:
            return default
        if self.answer is None:
            return False
        reply = (self.answer(f"  {question} [{'Y/n' if default else 'y/N'}] ") or "").strip().lower()
        return default if not reply else reply in ("y", "yes")

    def line(self, mark, text, *more):
        self.failed = self.failed or mark == FAILED
        self.out(f"{mark} {text}")
        for extra in more:
            self.out(f"    {extra}")


def lucy_config_platform(platform):
    import lucytop.core.python as lucy_python
    return lucy_python.platform_key(platform or sys.platform)


def _input(prompt):
    try:
        return input(prompt)
    except EOFError:
        return ""


def table():
    return lucy_config.load(DATA)


# Versions ------------------------------------------------------------------------------------------------------------

def package_version():
    try:
        return tomllib.loads((REPO/"pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    except (OSError, KeyError, ValueError):
        return "?"


def dependencies():
    try:
        return list(tomllib.loads((REPO/"pyproject.toml").read_text(encoding="utf-8"))["project"]["dependencies"])
    except (OSError, KeyError, ValueError):
        return []


def deps_hash():
    return hashlib.sha256(json.dumps(sorted(dependencies())).encode()).hexdigest()[:16]


def commit(run=None):
    got = (run or _bounded)(["git", "-C", REPO, "rev-parse", "--short", "HEAD"], timeout=float(setting("git_timeout")))
    return got.stdout.strip() if got.returncode == 0 and got.stdout.strip() else None


def checkout_version(run=None):
    sha = commit(run)
    return f"{package_version()} ({sha})" if sha else package_version()


def source_hash(name):
    try:
        return hashlib.sha256((lucy_config.NATIVE/name).read_bytes()).hexdigest()[:16]
    except OSError:
        return None


# Tools ---------------------------------------------------------------------------------------------------------------

def managers(platform):
    """Package managers found on PATH, in the configured order for this platform."""
    data = table()
    return [name for name in data["order"].get(platform, []) if shutil.which(name)]


def brew_writable(ctx):
    got = ctx.run(["brew", "--prefix"], timeout=float(setting("git_timeout")))
    prefix = got.stdout.strip() if got.returncode == 0 else ""
    return bool(prefix) and os.access(prefix, os.W_OK)


def system_line(manager, tools):
    entry = table()["managers"][manager]
    return entry["install"].format(packages=" ".join(entry["packages"][t] for t in tools))


def toolchain_name(platform=None, machine=None):
    """micromamba's platform name for this machine (install.toolchain.platforms), or None."""
    plat = lucy_config_platform(platform)
    machine = (machine or _platform.machine()).lower()
    machine = {"amd64": "x86_64", "aarch64" if plat == "darwin" else "arm64": "arm64" if plat == "darwin" else "aarch64"}.get(machine, machine)
    return setting("toolchain.platforms").get(f"{plat}-{machine}")


def toolchain_url(platform=None, machine=None):
    """The pinned micromamba download for this machine (install.toolchain.url, .version, .platforms), or None."""
    name = toolchain_name(platform, machine)
    return setting("toolchain.url").format(platform=name, version=setting("toolchain.version")) if name else None


def toolchain_sha256(platform=None, machine=None):
    """The pinned sha256 of that download (install.toolchain.sha256), "" when none is pinned."""
    name = toolchain_name(platform, machine)
    return str((setting("toolchain.sha256") or {}).get(name) or "") if name else ""


def user_tools(ctx, tools):
    """The user-space toolchain (no root): install.sh --user-tools downloads the pinned micromamba over HTTPS, checks it
    against the sha256 pinned in config, and puts the pinned packages from conda-forge into <data folder>/tools/env;
    every step bounded. Returns the env's bin folder or None."""
    url, digest = toolchain_url(ctx.platform), toolchain_sha256(ctx.platform)
    if not url:
        ctx.line(FAILED, f"no user-space toolchain for this machine ({ctx.platform} {_platform.machine()})")
        return None
    if not digest:
        ctx.line(FAILED, f"no sha256 pinned for {url} in install.toolchain.sha256 (config/lucytop.yaml); not downloaded")
        return None
    folder = lucy_config.tools_dir()
    env = {**os.environ, "LUCYTOP_TOOLS_DIR": str(folder), "LUCYTOP_MICROMAMBA_URL": url, "LUCYTOP_MICROMAMBA_SHA256": digest,
           "LUCYTOP_TOOL_PACKAGES": " ".join(setting("toolchain.packages")), "LUCYTOP_CHANNEL": str(setting("toolchain.channel")),
           "LUCYTOP_TOOL_TIMEOUT": str(int(setting("tool_timeout"))), "LUCYTOP_CONNECT_TIMEOUT": str(int(setting("download_connect_timeout"))),
           "LUCYTOP_DOWNLOAD_TIMEOUT": str(int(setting("download_timeout")))}
    got = ctx.run(["bash", INSTALL_SH, "--user-tools", "--yes"], timeout=float(setting("tool_timeout"))+float(setting("download_timeout"))+30, env=env)
    if got.returncode != 0:
        ctx.line(FAILED, "user-space toolchain failed", *(got.stderr or got.stdout or "").strip().splitlines()[-3:])
        return None
    return folder/"env"/"bin"


def have_tmux():
    return lucy_config.tmux() != "tmux" or bool(shutil.which("tmux"))


# Steps ---------------------------------------------------------------------------------------------------------------

def _sqlite():
    """This Python's SQLite, what it lacks for the log, and whether it can hold vector tables."""
    import lucytop.storage.db as lucy_db
    import lucytop.storage.features as lucy_features
    import lucytop.storage.vec as lucy_vec
    has = lucy_features.of()
    less = [what for ok, what in ((has.jsonb, "message bodies are kept as text (JSONB needs 3.45)"), (has.strict, "tables aren't STRICT (3.37)")) if not ok]
    with closing(lucy_db.plain(":memory:")) as db:
        version, why = lucy_vec.load(db)
    return f"SQLite {'.'.join(map(str, has.version))}: "+"; ".join(
        [*less, f"vector tables: sqlite-vec {version.lstrip('v')}" if version else f"vectors are searched with numpy ({why})"])


def step_preflight(ctx, rec):
    if ctx.platform not in ("darwin", "linux"):
        ctx.line(FAILED, f"LucyTop runs on macOS and Linux, not {ctx.platform}")
        return False
    system = f"macOS {_platform.mac_ver()[0] or '?'}" if ctx.mac else f"Linux {_platform.release()}"
    py = ".".join(map(str, sys.version_info[:3]))
    found = {name: shutil.which(name) for name in ("swiftc", "claude")}
    cols, rows = shutil.get_terminal_size((0, 0))
    want = (int(setting("min_columns")), int(setting("min_rows")))
    notes = [f"Python {py} ({sys.executable})", _sqlite(), f"tmux: {lucy_config.tmux() if have_tmux() else 'missing'}"]
    if ctx.mac:
        notes.append("swiftc: " + (found["swiftc"] or "missing (sensors and the app list are reduced)"))
    else:
        notes += ["Swift helpers: skipped on Linux; reduced:"] + [f"  {r}" for r in table()["linux"]["reduced"]] + table()["linux"]["notes"]
    notes.append("claude: " + (found["claude"] or "missing (Lazy's AI and Lucy Claude need it; see docs/llm-providers.md)"))
    if cols and rows and (cols < want[0] or rows < want[1]):
        notes.append(f"terminal {cols}x{rows}: LucyTop wants at least {want[0]}x{want[1]}")
    mgrs = managers(ctx.platform)
    notes.append("package managers: " + (", ".join(mgrs) if mgrs else "none found"))
    ctx.line(OK, f"preflight: {system}", *notes)
    return True


def step_tools(ctx, rec):
    """tmux: present, else brew (user-writable prefix), else the user-space toolchain, else the printed system line."""
    if have_tmux():
        ctx.line(OK, f"tmux {lucy_config.tmux()}")
        return True
    mgrs = managers(ctx.platform)
    if ctx.check:
        ctx.line(CHANGED, "would install tmux (Homebrew if writable, else the user-space toolchain; never sudo)")
        return True
    if "brew" in mgrs and brew_writable(ctx) and ctx.ask("Install tmux with Homebrew (brew install tmux)?", True):
        got = ctx.run(["brew", "install", table()["managers"]["brew"]["packages"]["tmux"]], timeout=float(setting("tool_timeout")))
        if got.returncode == 0 and have_tmux():
            ctx.line(CHANGED, f"installed tmux with Homebrew: {lucy_config.tmux()}")
            rec.setdefault("installed", {})["brew"] = sorted({*rec.get("installed", {}).get("brew", []), "tmux"})
            return True
        ctx.line(FAILED, "brew install tmux failed", *(got.stderr or "").strip().splitlines()[-2:])
    url, tools = toolchain_url(ctx.platform), lucy_config.tools_dir()
    if url and not toolchain_sha256(ctx.platform):   # refused before asking: nothing to agree to
        ctx.line(FAILED, f"no sha256 pinned for {url} in install.toolchain.sha256 (config/lucytop.yaml); not offered")
    elif url and ctx.ask(f"Download micromamba {setting('toolchain.version')} ({url}; checked against the sha256 pinned in "
                       f"config/lucytop.yaml) into {tools} and install {', '.join(setting('toolchain.packages'))} from "
                       f"{setting('toolchain.channel')} there (no root)?", True):
        ours = tools if not tools.exists() else tools/"env" if not (tools/"env").exists() else None   # never adopt what was there
        if user_tools(ctx, ["tmux"]) and have_tmux():
            if ours:
                rec["tools"] = {"dir": str(ours), "tmux": lucy_config.tmux()}
            ctx.line(CHANGED, f"user-space toolchain in {lucy_config.tools_dir()}: tmux {lucy_config.tmux()}")
            return True
    printed = [system_line(m, ["tmux"]) for m in mgrs if table()["managers"][m]["sudo"]]
    ctx.line(FAILED, "tmux is required and was not installed; nothing else was changed",
             *([f"run it yourself (the installer never uses sudo): {line}" for line in printed]
               or ["install tmux, or rerun ./install.sh and accept the user-space toolchain"]))
    return False


def step_data(ctx, rec):
    folder = lucy_config.data_dir()
    loose = [p for p in (folder.iterdir() if folder.is_dir() else []) if p.is_file() and not p.is_symlink() and p.stat().st_mode & 0o077]
    fine = folder.is_dir() and not folder.stat().st_mode & 0o077 and not loose
    if fine:
        ctx.line(OK, f"data folder {folder}")
    elif ctx.check:
        ctx.line(CHANGED, f"would create or tighten {folder} (0700, files 0600)")
    else:
        folder.parent.mkdir(parents=True, exist_ok=True)   # the owner's own ancestors stay as they are (0755)
        lucy_config.private_folder(folder)
        os.chmod(folder, 0o700)
        for p in loose:
            os.chmod(p, 0o600)
        ctx.line(CHANGED, f"data folder {folder} (0700, files 0600)")
    return True


def base_python():
    """The interpreter a new private environment is built on: the user-space toolchain's when the installer put one
    in place, else the base of the running one (never a temporary bootstrap environment)."""
    local = lucy_config.tools_dir()/"env"/"bin"/"python3"
    if os.access(local, os.X_OK):
        return str(local)
    return getattr(sys, "_base_executable", None) or sys.executable


def venv_ok(ctx, python):
    got = ctx.run([python, "-c", "import " + ", ".join(setting("modules"))], timeout=float(setting("verify_timeout")))
    return got.returncode == 0


def pip_install(ctx, python):
    return ctx.run([python, "-m", "pip", "install", "--disable-pip-version-check", "-q", *dependencies()],
                   timeout=float(setting("pip_timeout")))


def step_venv(ctx, rec):
    venv = lucy_config.venv_dir()
    import lucytop.core.python as lucy_python
    python = lucy_python.venv_python(str(venv))
    exists = os.path.exists(python)
    current = exists and rec.get("deps") == deps_hash() and venv_ok(ctx, python)
    if current:
        ctx.line(OK, f"private environment {venv}")
        return True
    if ctx.check:
        ctx.line(CHANGED, f"would {'refresh' if exists else 'create'} the private environment {venv} ({', '.join(dependencies())})")
        return True
    if not exists:
        got = ctx.run([base_python(), "-m", "venv", venv], timeout=float(setting("venv_timeout")))
        if got.returncode != 0 or not os.path.exists(python):
            ctx.line(FAILED, f"could not create {venv}", *(got.stderr or "").strip().splitlines()[-2:])
            return False
        rec["venv"] = str(venv)
    got = pip_install(ctx, python)
    if got.returncode != 0 or not venv_ok(ctx, python):
        ctx.line(FAILED, f"installing {', '.join(dependencies())} into {venv} failed", *(got.stderr or "").strip().splitlines()[-3:])
        return False
    rec["deps"] = deps_hash()   # rec["venv"] only when this install created it: uninstall removes only that
    ctx.line(CHANGED, f"private environment {venv} ({', '.join(dependencies())})")
    return True


def bin_dir():
    return Path(os.path.expanduser(str(setting("bin_dir"))))


def links():
    """{link path: checkout front door} for install.commands."""
    return {bin_dir()/name: REPO/target for name, target in setting("commands").items()}


def _points_at(link, target):
    return link.is_symlink() and os.path.realpath(link) == os.path.realpath(target)


def owned_links(rec):
    """{link: {"previous": old link target} | {"backup": moved file} | {}} for links the installer made."""
    got = rec.get("links") or {}
    return {p: {} for p in got} if isinstance(got, list) else dict(got)


def free_backup(link):
    """<name>.before-lucytop, or .before-lucytop.1, .2, … : never an earlier backup."""
    backup, n = link.with_name(link.name+".before-lucytop"), 0
    while backup.exists() or backup.is_symlink():
        n += 1
        backup = link.with_name(f"{link.name}.before-lucytop.{n}")
    return backup


def step_commands(ctx, rec, upgrade=False):
    """Link the front doors. A link already pointing here is kept as the owner's (never removed by uninstall); anything
    else in the way is replaced only on an explicit yes (default no, so never under --yes), and what was there is
    recorded so uninstall puts it back. Upgrade only re-creates links the installer made that have gone missing."""
    for link, target in links().items():
        owned, key = owned_links(rec), str(link)
        present = link.exists() or link.is_symlink()
        if _points_at(link, target):
            if key not in owned and key not in rec.get("links_kept", []) and not ctx.check:
                rec["links_kept"] = sorted({*rec.get("links_kept", []), key})
                ctx.line(OK, f"command {link} -> {target} (already there: kept as yours, never removed by --uninstall)")
            else:
                ctx.line(OK, f"command {link} -> {target}")
            continue
        if upgrade and (key not in owned or present):
            if key in owned:
                ctx.line(OK, f"left {link} (now {os.path.realpath(link)}; changed since install)")
            continue
        what = f"a link to {os.readlink(link)}" if link.is_symlink() else "a file" if present else ""
        if ctx.check:
            ctx.line(CHANGED, f"would link {link} -> {target}" + (f" (it is {what}: asks first, default no)" if what else ""))
            continue
        entry = {}
        if present:
            if link.is_dir() and not link.is_symlink():
                ctx.line(FAILED, f"{link} is a folder; not replaced")
                continue
            if not ctx.ask(f"{link} is {what}. Replace it with a link to {target}? (--uninstall puts it back)", False):
                ctx.line(OK, f"kept {link} ({what}{'; --yes never replaces it' if ctx.yes else ''}); "
                         f"run {target} directly, or rerun ./install.sh and answer yes")
                continue
            if link.is_symlink():
                entry = {"previous": os.readlink(link)}
                link.unlink()
            else:
                backup = free_backup(link)
                os.replace(link, backup)
                entry = {"backup": str(backup)}
            if owned.get(key):   # replaced before: uninstall puts back what was there before the first install
                ctx.out(f"    kept the first record for {link}" + (f"; the file is in {entry['backup']}" if entry.get("backup") else ""))
                entry = owned[key]
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(target)
        owned[key] = entry
        rec["links"] = owned
        ctx.line(CHANGED, f"command {link} -> {target}" + (f" (was {what}; recorded)" if what else ""))
    if str(bin_dir()) not in os.environ.get("PATH", "").split(os.pathsep):
        ctx.out(f"    {bin_dir()} is not on PATH; add this line to your shell profile: "
                + table()["path_line"].format(bin_dir=str(bin_dir()).replace(os.path.expanduser("~"), "$HOME", 1)))
    return True


def sensor_target():
    import lucytop.jobs.connections as lucy_connections
    return lucy_connections.sensor_target()


def prune_helpers(ctx):
    """Old LucySensors builds in <data folder>/bin (one per source change); the current one stays."""
    current, gone = sensor_target(), []
    for old in sorted(lucy_config.bin_dir().glob("lucy-sensors-*")):
        if old != current and old.is_file():
            old.unlink()
            gone.append(old.name)
    if gone:
        ctx.line(CHANGED, f"removed {len(gone)} old Swift helper build(s): {', '.join(gone)}")


def step_swift(ctx, rec):
    if not ctx.mac:
        ctx.line(OK, "Swift helpers: not used on Linux")
        return True
    if not shutil.which("swiftc"):
        ctx.line(OK, "Swift helpers: swiftc not found, skipped (sensors and the app list are reduced; xcode-select --install adds it)")
        return True
    built, cache, done = rec.get("swift", {}), lucy_config.bin_dir(), []
    wanted = {"LucySensors.swift": sensor_target(), "LucyApps.swift": cache/"lucy-apps-warm"}
    todo = [n for n in SWIFT if not (built.get(n) == source_hash(n) and (n != "LucySensors.swift" or wanted[n].exists()))]
    if not todo:
        ctx.line(OK, f"Swift helpers built in {cache}")
        return True
    if ctx.check:
        ctx.line(CHANGED, f"would compile {', '.join(todo)} into {cache}")
        return True
    lucy_config.private_folder(cache)
    for name in todo:
        got = ctx.run(["swiftc", "-module-cache-path", cache/"swift-modules", lucy_config.NATIVE/name, "-o", wanted[name]],
                      timeout=float(setting("swift_timeout")))
        if got.returncode != 0:
            ctx.line(FAILED, f"compiling {name} failed (LucyTop still runs; it retries on demand)",
                     *(got.stderr or "").strip().splitlines()[-2:])
            continue
        built[name] = source_hash(name)
        done.append(name)
    if done:
        rec["swift"] = dict(built)
        ctx.line(CHANGED, f"compiled {', '.join(done)} into {cache}")
    return True


def service_loaded(ctx):
    import lucytop.plane.service as lucy_service
    label = lucy_service.label()
    argv = (["launchctl", "print", f"gui/{os.getuid()}/{label}"] if ctx.mac
            else ["systemctl", "--user", "is-active", f"{label}.service"])
    return ctx.run(argv, timeout=float(lucy_config.get("collector.call_timeout"))).returncode == 0


def venv_or_current():
    import lucytop.core.python as lucy_python
    python = lucy_python.venv_python(str(lucy_config.venv_dir()))
    return python if os.path.exists(python) else sys.executable


def stable_python():
    """The interpreter written into commands that outlive this run (login service, Claude Code hook and MCP server):
    the one lucy_python.ensure() settles on (the private environment when there is one), never install.sh's
    temporary PyYAML environment."""
    import lucytop.core.python as lucy_python
    return lucy_python.chosen() or venv_or_current()


def service_record(rec):
    """The service install manages: {"label", "file"} when it created it, else the owner's pre-existing one it
    repointed ({"label", "file", "argv": its command before}), else None."""
    return rec.get("service") or rec.get("service_previous")


def step_service(ctx, rec):
    """Offer the login service. One that was there before install stays the owner's: its command is recorded
    (service_previous) before it is pointed at the stable Python, and uninstall puts that command back."""
    import lucytop.plane.service as lucy_service
    if lucy_service.refusal():   # never boots out or replaces the owner's service from a scratch HOME
        ctx.line(FAILED, f"collector service {lucy_service.label()}: {lucy_service.refusal()[len('Failed: '):]} "
                 "(set LUCYTOP_COLLECTOR_LABEL to a test label)")
        return False
    path, python = lucy_service.unit_path(ctx.platform), stable_python()
    command, loaded = lucy_service.program(ctx.platform), path.exists() and service_loaded(ctx)
    ours = rec.get("service") or (rec.get("service_previous") or {}).get("label") == lucy_service.label()
    if path.exists() and not lucy_service.disabled() and loaded and command and command[0] == python:
        ctx.line(OK, f"collector service {lucy_service.label()} ({path})")
        return True
    before = path.exists() and not ours and not lucy_service.disabled() and loaded
    if ctx.check:
        ctx.line(CHANGED, f"would point the collector service {lucy_service.label()} at {python} ({path}; --uninstall puts "
                 "its command back)" if before else f"would offer the collector login service {lucy_service.label()} ({path})")
        return True
    question = (f"Point your collector service {lucy_service.label()} at {python} (--uninstall puts its command back)?"
                if before else "Turn on the collector login service (one collector keeps the readings while you are logged in)?")
    if not ctx.ask(question, True):
        ctx.line(OK, f"collector service {'left as it is' if before else 'left off'} (your choice; lucytop.py --collector on turns it on)")
        return True
    existed = path.exists()
    if existed and not ours and command and "service_previous" not in rec:   # recorded before it is rewritten
        rec["service_previous"] = {"label": lucy_service.label(), "file": str(path), "argv": command}
    lucy_service.set_disabled(False)
    message = lucy_service.install(run=ctx.run, platform=ctx.platform, python=python)
    if message.startswith("Failed"):
        ctx.line(FAILED, message)
        return False
    if not existed:   # a service that was there before install stays the owner's: uninstall never removes it
        rec["service"] = {"label": lucy_service.label(), "file": str(path)}
    ctx.line(CHANGED, f"collector service: {message}")
    return True


def step_linger(ctx, rec):
    if ctx.mac or not setting("offer_linger"):
        return True
    user = os.environ.get("USER") or os.environ.get("LOGNAME") or "$USER"
    ctx.line(OK, "collector while logged out: optional; run it yourself if you want it (may need admin rights; never run here):",
             table()["linux"]["linger"].format(user=user))
    return True


def step_access(ctx, rec):
    import lucytop.plane.access as lucy_access
    state = lucy_access.status()
    if state.get("server") and state.get("hook"):
        ctx.line(OK, "Claude Code access on")
        return True
    if not state.get("cli"):
        ctx.line(OK, "Claude Code access: off (no claude CLI; see docs/llm-providers.md)")
        return True
    if ctx.check or ctx.yes:
        ctx.line(OK, "Claude Code access: off (offered only; it edits Claude Code's own settings: lucytop.py --claude-access on)")
        return True
    if not ctx.ask("Give plain Claude Code read-only access to LucyTop's state (edits ~/.claude/settings.json and ~/.claude.json)?", False):
        ctx.line(OK, "Claude Code access left off (your choice; lucytop.py --claude-access on)")
        return True
    message = lucy_access.on(python=stable_python())
    if message.startswith("Error") or message == lucy_access.NOT_FOUND:
        ctx.line(FAILED, f"Claude Code access: {message}")
        return False
    rec["access"] = True
    ctx.line(CHANGED, f"Claude Code access: {message}")
    return True


# LLM providers -------------------------------------------------------------------------------------------------------

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None   # a redirect is an error: the GET never leaves the configured local address


def probe(url, count, timeout):
    """One read-only GET (no prompt, no credentials, no body): the number of models listed, or None if unreachable."""
    request = urllib.request.Request(url, method="GET", headers={"Accept": "application/json"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)   # never via a proxy, never elsewhere
    try:
        with opener.open(request, timeout=timeout) as reply:   # noqa: S310 (a configured local URL)
            data = json.loads(reply.read(65536) or b"{}")
    except (OSError, ValueError):
        return None
    items = data.get(count) if isinstance(data, dict) else None
    return len(items) if isinstance(items, list) else 0


def detect_providers(entries=None, timeout=None, total=None):
    """[{name, found, how, now, later}] from llm_providers.yaml: CLIs looked up on PATH (never run), HTTP probes in
    parallel, each bounded by timeout and all of them by total seconds."""
    entries = lucy_config.load(PROVIDERS)["providers"] if entries is None else entries
    timeout = float(setting("providers.timeout")) if timeout is None else timeout
    total = float(setting("providers.total_seconds")) if total is None else total
    found = []
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=max(1, sum(1 for e in entries if e.get("probe"))))
    try:
        futures = {i: pool.submit(probe, e["probe"], e.get("count", "data"), timeout) for i, e in enumerate(entries) if e.get("probe")}
        deadline = time.monotonic()+total
        for i, entry in enumerate(entries):
            how = []
            cli = shutil.which(entry["cli"]) if entry.get("cli") else None
            if cli:
                how.append(f"{entry['cli']} CLI ({cli})")
            if i in futures:
                try:
                    models = futures[i].result(timeout=max(0.0, deadline-time.monotonic()))
                except concurrent.futures.TimeoutError:
                    models = None
                if models is not None:
                    how.append(f"server {entry['probe'].split('/')[2]} ({models} models)")
            found.append({"name": entry["name"], "found": bool(how), "how": " · ".join(how),
                          "now": entry.get("now", ""), "later": entry.get("later", "")})
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return found


def step_providers(ctx, rec):
    providers = detect_providers()
    seen = [p for p in providers if p["found"]]
    rec["providers"] = {p["name"]: p["how"] for p in seen}
    ctx.line(OK, "LLM providers: " + (", ".join(p["name"] for p in seen) if seen else "none found"),
             *[f"{p['name']}: {p['how']}; now: {p['now']}; after Stage 3: {p['later']}" for p in seen],
             "docs/llm-providers.md: what each provider does in LucyTop and how to set it up")
    return True


# Knowledge model -----------------------------------------------------------------------------------------------------

def _sha256(path):
    """sha256 of a regular file (no symlink followed), or None."""
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except OSError:
        return None
    digest = hashlib.sha256()
    with os.fdopen(fd, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def step_model(ctx, rec, kind="minilm"):
    """Knowledge model: the embedding model's files (knowledge.models.<kind>, repo-only), downloaded over HTTPS only
    after an explicit yes (default no, so --yes never downloads) into <data folder>/models/<kind>/, each checked
    against its pinned sha256 before it is kept; files whose hash matches are kept (--upgrade too). An empty pin skips
    the step: nothing is offered or downloaded, and LucyTop's recall is keyword-only."""
    import lucytop.knowledge.embed as lucy_embed
    ctx.line(OK, lucy_embed.describe())   # plan 35 T3: the embedder switch, read-only
    entry, want = lucy_config.get("knowledge.models").get(kind) or {}, lucy_embed.pins(kind)
    if not all(want.values()):
        ctx.line(OK, f"knowledge model: not pinned — keyword-only (knowledge.models.{kind} in config/lucytop.yaml)")
        return True
    folder = lucy_embed.folder(kind)
    todo = [(name, file) for name, file in lucy_embed.FILES.items() if _sha256(folder/file) != want[name]]
    if not todo:
        ctx.line(OK, f"knowledge model {kind} in {folder}")
        return True
    urls = {name: str(entry.get(f"url_{name}") or "") for name, _ in todo}
    if [u for u in urls.values() if not u.startswith("https://")]:
        ctx.line(FAILED, f"knowledge model: knowledge.models.{kind} needs HTTPS URLs; not downloaded")
        return False
    if ctx.check:
        ctx.line(CHANGED, f"would offer the knowledge model {kind} (download into {folder}, default no; keyword-only without it)")
        return True
    if not ctx.ask(f"Download the knowledge model MiniLM ({', '.join(urls.values())}; checked against the sha256 pinned "
                   f"in config/lucytop.yaml) into {folder}? Without it recall is keyword-only", False):
        ctx.line(OK, "knowledge model: not downloaded (keyword-only; rerun ./install.sh and answer y to add it)")
        return True
    lucy_config.private_folder(folder)
    wait = float(setting("download_timeout"))
    for name, file in todo:
        fd, tmp = tempfile.mkstemp(prefix=f".{file}.", suffix=".part", dir=folder)   # random name, 0600, O_EXCL
        os.close(fd)
        tmp = Path(tmp)
        try:
            got = ctx.run(["curl", "-fsSL", "--proto", "=https", "--proto-redir", "=https", "--connect-timeout",
                           str(int(setting("download_connect_timeout"))), "--max-time", str(int(wait)), "-o", str(tmp),
                           urls[name]], timeout=wait+30)
            if got.returncode != 0 or _sha256(tmp) != want[name]:
                ctx.line(FAILED, f"knowledge model: {file} " + (f"download failed ({urls[name]})" if got.returncode else
                         "sha256 differs from the pin; not kept"), *(got.stderr or "").strip().splitlines()[-2:])
                return False
            os.chmod(tmp, 0o600)
            os.replace(tmp, folder/file)
        finally:
            tmp.unlink(missing_ok=True)   # gone already after os.replace; never left behind otherwise
    rec.setdefault("models", {})[kind] = str(folder)
    ctx.line(CHANGED, f"knowledge model {kind} in {folder} (sha256 checked)")
    return True


# Dependency inventory (--check only) ---------------------------------------------------------------------------------

DOC = "docs/install-dependencies.md"
IMPORT_NAMES = {"pyyaml": "yaml"}   # pyproject distribution name (lower case) -> import name, where they differ
LOOPBACK = ("127.0.0.1", "localhost", "::1")
WITHOUT = {"numpy": "the knowledge library, its librarian and memories are off without it",
           "sqlite_vec": "vectors are searched with numpy without it",
           "mcp": "Lucy Claude's tools need it"}   # what an absent package costs; the rest: keyword-only recall
_PACKAGES = """
import importlib, importlib.metadata as md, json, sys
out = {}
for pair in sys.argv[1:]:
    dist, mod = pair.split("=", 1)
    try:
        importlib.import_module(mod)
    except Exception:
        out[mod] = None
        continue
    try:
        out[mod] = md.version(dist)
    except Exception:
        out[mod] = "?"
print(json.dumps(out))
"""
# (tool, who needs it, required: True everywhere, "darwin" on macOS only, False optional; macOS-only tools say so)
TOOLS_PRESENT = (
    ("man", "manual pages in the knowledge library", False, False),
    ("mandoc", "manual pages in the knowledge library", False, False),
    ("mdfind", "Spotlight's usage signal for the knowledge library", False, True),
    ("mdls", "Spotlight's usage signal for the knowledge library", False, True),
    ("git", "recent changes in the usage score; the checkout's version", False, False),
    ("curl", "the knowledge model download (install.sh: the micromamba download)", True, False),
    ("lsof", "Connections (F3), listening ports, the models pane (Linux falls back to ss)", "darwin", False),
    ("leaf", "Lucy Control's leaf pane (else less -R and $EDITOR); the Mind pane's Mermaid graph (leaf 1.29+, else Markdown)", False, False),
    ("docker", "the Docker pane", False, False),
    ("tailscale", "Tailscale rows in Connections", False, False),
)


def tailscale_app():
    return str(lucy_config.load("config/data/connections.yaml").get("tailscale_app") or "")


def ollama_probe_url():
    """The registry's ollama probe (config/data/llm_providers.yaml), or None."""
    for entry in lucy_config.load(PROVIDERS)["providers"]:
        if entry.get("id") == "ollama":
            return entry.get("probe")
    return None


def embed_model_name():
    return str(lucy_config.get("knowledge.ollama_model") or "")


def ollama_models(url, timeout):
    """Model names a loopback ollama lists (one GET of /api/tags, no proxy, no redirect), or None: unreachable, or the
    URL is not plain http on loopback (then nothing is asked at all)."""
    parts = urllib.parse.urlsplit(str(url or ""))
    if parts.scheme != "http" or parts.hostname not in LOOPBACK:
        return None
    request = urllib.request.Request(url, method="GET", headers={"Accept": "application/json"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)
    try:
        with opener.open(request, timeout=timeout) as reply:   # noqa: S310 (loopback only, checked above)
            data = json.loads(reply.read(1 << 20) or b"{}")
    except (OSError, ValueError):
        return None
    items = data.get("models") if isinstance(data, dict) else None
    return [str(m.get("name") or m.get("model") or "") for m in items if isinstance(m, dict)] if isinstance(items, list) else []


def has_model(names, want):
    """want (nomic-embed-text, or with a tag) among ollama's names (nomic-embed-text:latest)."""
    return any(n == want or (":" not in want and n.split(":", 1)[0] == want) for n in names)


def data_caps():
    """{store: MB} the data folder's capped files may reach (docs/design/37 §4.3)."""
    get = lucy_config.get
    return {"state.sqlite3": int(get("store.max_mb")), "knowledge.sqlite3": int(get("knowledge.max_mb")),
            "world.sqlite3": int(get("mind.max_mb")), "Lazy databases": 2*int(get("store.lazy_max_mb"))}


def _first_line(got):
    lines = ((got.stdout or "")+"\n"+(got.stderr or "")).strip().splitlines()
    return lines[0].strip() if lines else ""


def _version(ctx, argv):
    """(version text, None) or (None, why): one bounded probe."""
    got = ctx.probe(argv, timeout=float(setting("probe_timeout")))
    if got.returncode == 124:
        return None, f"timed out after {float(setting('probe_timeout')):g}s"
    if got.returncode != 0:
        return None, f"exited {got.returncode}: {_first_line(got)[:120]}"
    return _first_line(got) or "?", None


def _packages(ctx):
    """[(note, required missing?)] for pyproject's dependencies, imported in the private environment (else this Python)."""
    import lucytop.core.python as lucy_python
    venv_python = lucy_python.venv_python(str(lucy_config.venv_dir()))
    python = venv_python if os.path.exists(venv_python) else sys.executable
    where = "private environment" if python == venv_python else f"{python}; no private environment yet"
    pairs = []
    for dep in dependencies():
        dist = re.match(r"[A-Za-z0-9._-]+", dep).group()
        pairs.append((dist, IMPORT_NAMES.get(dist.lower(), dist.lower().replace("-", "_"))))
    got = ctx.probe([python, "-B", "-c", _PACKAGES, *(f"{d}={m}" for d, m in pairs)], timeout=float(setting("probe_timeout")))
    try:
        found = json.loads((got.stdout or "").strip().splitlines()[-1]) if got.returncode == 0 else None
    except (ValueError, IndexError):
        found = None
    required, out = set(setting("modules")), []
    for dist, mod in pairs:
        need = mod in required
        if found is None:
            out.append((f"{dist}: unknown (the import probe in {where} {'timed out' if got.returncode == 124 else 'failed'})", False))
        elif found.get(mod):
            out.append((f"{dist}: present {found[mod]} ({where})", False))
        elif need:
            out.append((f"{dist}: missing (required; {WITHOUT.get(mod, 'LucyTop needs it')}; the private environment step installs it)", True))
        else:
            out.append((f"{dist}: optional-absent ({WITHOUT.get(mod, 'recall is keyword-only without it')})", False))
    return out


def _tools(ctx):
    out = []
    tmux = shutil.which(lucy_config.tmux()) if have_tmux() else None
    swiftc, claude = shutil.which("swiftc"), shutil.which("claude")
    rows = [("tmux", tmux, ["-V"], True), ("claude", claude, ["--version"], False)]
    if ctx.mac:
        rows.insert(1, ("swiftc", swiftc, ["--version"], False))
    else:
        out.append(("swiftc: not used on Linux", False))
    for name, path, flag, need in rows:
        if not path:
            out.append((f"{name}: " + ("missing (required)" if need else "optional-absent" + (
                " (sensors and the app list are reduced; xcode-select --install adds it)" if name == "swiftc" else
                " (Lazy's AI and Lucy Claude need it; see docs/llm-providers.md)")), need))
            continue
        if name == "swiftc" and os.path.realpath(path) == "/usr/bin/swiftc" and ctx.probe(
                ["/usr/bin/xcode-select", "-p"], timeout=float(setting("probe_timeout"))).returncode != 0:
            out.append(("swiftc: optional-absent (no Command Line Tools; xcode-select --install adds them)", False))
            continue   # the /usr/bin shim alone would open the Command Line Tools dialog: never run it
        version, why = _version(ctx, [path, *flag])
        out.append((f"{name}: present {version} ({path})" if version else f"{name}: present ({path}); version unknown ({why})", False))
    for name, who, need, mac_only in TOOLS_PRESENT:
        if mac_only and not ctx.mac:
            out.append((f"{name}: not used on Linux", False))
            continue
        need = need is True or (need == "darwin" and ctx.mac)
        path = shutil.which(name) or (tailscale_app() if name == "tailscale" and os.access(tailscale_app() or "/nonexistent", os.X_OK) else None)
        if path:
            out.append((f"{name}: present ({path})", False))
        else:
            out.append((f"{name}: {'missing (required' if need else 'optional-absent ('}{': ' if need else ''}{who})", need))
    return out


def _ollama():
    url, model = ollama_probe_url(), embed_model_name()
    host = urllib.parse.urlsplit(str(url or "")).netloc or "?"
    if not url or urllib.parse.urlsplit(str(url)).hostname not in LOOPBACK:
        return f"ollama server: skipped (the configured probe {url!r} is not loopback)"
    names = ollama_models(url, float(setting("providers.timeout")))
    if names is None:
        return f"ollama server: optional-absent (nothing answers on {host}; the long space and knowledge.embedder ollama need it with {model})"
    return (f"ollama server: present {host} ({len(names)} models); {model} " +
            ("present" if has_model(names, model) else "absent (a model Decision pulls it; the installer never does)"))


def _minilm(kind="minilm"):
    import lucytop.knowledge.embed as lucy_embed
    entry, want = lucy_config.get("knowledge.models").get(kind) or {}, lucy_embed.pins(kind)
    rev = re.search(r"/resolve/([0-9a-f]{7,40})/", str(entry.get("url_model") or ""))
    pinned = f"pinned to revision {rev.group(1)} and sha256" if rev else "pinned by sha256"
    if not all(want.values()):
        return f"knowledge model {kind}: optional-absent (not pinned in knowledge.models.{kind}: keyword-only)"
    folder = lucy_embed.folder(kind)
    bad = [file for name, file in lucy_embed.FILES.items() if _sha256(folder/file) != want[name]]
    if not bad:
        return f"knowledge model {kind}: present, sha256 matches the pin; {pinned} ({folder})"
    if all(not os.path.lexists(folder/f) for f in bad):
        return (f"knowledge model {kind}: optional-absent ({', '.join(bad)} not in {folder}; {pinned}; keyword-only "
                "recall without it; ./install.sh offers it, default no)")
    return f"knowledge model {kind}: missing ({', '.join(bad)} sha256 differs from the pin, not used; {pinned})"


def _disk():
    caps, folder = data_caps(), lucy_config.data_dir()
    where = next((p for p in (folder, *folder.parents) if p.exists()), Path("/"))
    try:
        free = shutil.disk_usage(where)[2] >> 20
    except OSError as exc:
        return f"free disk: unknown ({exc})"
    total = sum(caps.values())
    parts = ", ".join(f"{k} {v}" for k, v in caps.items())
    return (f"free disk: {free} MB at {where}; " + ("enough for" if free >= total else "below") +
            f" the data folder's caps, {total} MB together ({parts}; store.data_max_mb {lucy_config.get('store.data_max_mb')} "
            "is a display ceiling; the vector snapshot has no cap)")


def step_dependencies(ctx, rec):
    """--check only: every item of docs/install-dependencies.md with its status (present and its version, missing,
    optional-absent). Read-only: bounded probes (install.probe_timeout each, the ollama GET providers.timeout, loopback
    only), nothing written, nothing downloaded."""
    if not ctx.check:
        return True
    items = _packages(ctx)+[(_sqlite(), False)]+_tools(ctx)+[(_ollama(), False), (_minilm(), False), (_disk(), False)]
    short = [note.split(":", 1)[0] for note, need in items if need]
    ctx.line(CHANGED if short else OK, "dependencies: " + (f"missing {', '.join(short)}" if short else "everything required is present"),
             *[note for note, _ in items], f"{DOC}: everything LucyTop needs or may fetch, with sizes and sources")
    return True


# Verify and record ---------------------------------------------------------------------------------------------------

def heartbeat(wait):
    """True once a collector heartbeat is alive (read-only; never creates the store), within wait seconds."""
    import sqlite3
    import lucytop.plane.store as lucy_store
    import lucytop.storage.db as lucy_db
    deadline = time.monotonic()+wait
    while True:
        db = lucy_store.path()
        if db.exists():
            try:
                with closing(lucy_db.connect(db, "state", "ro", 1)) as conn:
                    if lucy_store.alive(conn, lucy_store.local_host(), float(lucy_config.get("collector.alive_age")), ("all", "service", "interactive")):
                        return True
            except sqlite3.Error:
                pass
        if time.monotonic() >= deadline:
            return False
        time.sleep(min(2.0, max(0.1, deadline-time.monotonic())))


def step_verify(ctx, rec):
    if ctx.check:
        return True
    python, problems = venv_or_current(), []
    for argv in ([python, REPO/"lazy", "doctor"], [python, REPO/"lucytop.py", "--snapshot", "info"]):
        got = ctx.run(argv, timeout=float(setting("verify_timeout")))
        if got.returncode not in (0, 1) or (argv[-1] == "info" and got.returncode != 0):
            problems.append(f"{' '.join(str(a) for a in argv[1:])} exited {got.returncode}: {(got.stderr or '').strip()[-200:]}")
    beat = heartbeat(ctx.wait) if service_record(rec) else None
    notes = [{True: "collector heartbeat seen", False: f"no collector heartbeat within {ctx.wait:g}s (LucyTop starts one on launch)",
              None: "collector service not installed (LucyTop starts a collector on launch)"}[beat],
             "start LucyTop with: lucytop"]
    if problems:
        ctx.line(FAILED, "verify", *problems, *notes)
        return False
    ctx.line(OK, "verify: lazy doctor and --snapshot info ran", *notes)
    return True


def step_backup(ctx, rec):
    """Before an upgrade changes any store: a snapshot, unpacked and checked. False stops the upgrade."""
    import sqlite3
    import lucytop.plane.store as lucy_store
    import lucytop.storage.backup as lucy_backup
    if ctx.check or not lucy_store.path().is_file():
        return True
    if not lucy_config.get("backup.enabled"):
        ctx.line(OK, "backup: off (backup.enabled), so nothing is kept from before this upgrade")
        return True
    try:
        where = lucy_backup.take()
        tested = lucy_backup.drill()
    except (lucy_backup.Refused, OSError, sqlite3.Error) as exc:
        ctx.line(FAILED, f"backup: {exc}", "nothing was upgraded; fix this, or set backup.enabled to false to go on without one")
        return False
    if not tested["ok"]:
        ctx.line(FAILED, f"backup: the one just made can't be restored: {tested['why']}", "nothing was upgraded")
        return False
    ctx.line(CHANGED, f"backup: {where}, restored once to check it")
    return True


def step_settings(ctx, rec):
    """Personal overrides of keys that moved (lazy.models.* -> llm.profiles.*.model) are moved once, as versions."""
    if ctx.check or not lucy_config.overrides_path().exists():
        return True
    import sqlite3
    try:
        import lucytop.llm.gateway as lucy_llm
        moved = lucy_llm.migrate()
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as exc:
        ctx.line(FAILED, f"settings: moving old overrides failed: {exc}")
        return False
    if moved:
        ctx.line(CHANGED, "settings: moved " + ", ".join(moved) + " to llm.profiles (undo in F8 Settings)")
    return True


def step_seed(ctx, rec, door="cli"):
    """The owner's seed pages and memories (plan 42 T12, knowledge/seed.py), through the owner door that runs the
    install or upgrade: missing ones written, edits never overwritten. A failure is reported and never fails the install."""
    try:
        import lucytop.knowledge.seed as lucy_seed
        if ctx.check:   # writes nothing: an estimate from the files and a read-only look at the store
            pages, memories = lucy_seed.preview()
            ctx.line(CHANGED if pages or memories else OK, f"seeds: would write {pages} pages, {memories} memories"
                     if pages or memories else "seeds: in place (edits kept)")
            return True
        mark = lucy_seed.fingerprint()
        if rec.get("seeds") == mark and lucy_seed.present():
            ctx.line(OK, "seeds: in place (edits kept)")
            return True
        got = lucy_seed.run(door)
    except Exception as exc:
        ctx.line(CHANGED, f"seeds: not written ({type(exc).__name__}: {exc}); the next upgrade tries again")
        return True
    rec["seeds"] = mark
    new = [p[:-3] for p, how in got["pages"].items() if how in ("wrote", "updated")]
    if new or got["memories"]:
        ctx.line(CHANGED, "seeds: " + ", ".join([*new, *([f"{len(got['memories'])} memories"] if got["memories"] else [])]))
    else:
        ctx.line(OK, "seeds: in place (edits kept)")
    return True


def step_record(ctx, rec, before):
    rec.update(version=checkout_version(ctx.run), checkout=str(REPO), data_dir=str(lucy_config.data_dir()),
               platform=ctx.platform, python=venv_or_current())
    rec.setdefault("installed_at", int(time.time()))
    if rec == before:
        ctx.line(OK, f"recorded in {record_path()}")
    elif ctx.check:
        ctx.line(CHANGED, f"would record what was installed in {record_path()}")
    else:
        lucy_config.write_private(record_path(), json.dumps(rec, indent=1, sort_keys=True)+"\n")
        ctx.line(CHANGED, f"recorded in {record_path()}")
    return True


def install(ctx):
    """The whole install, step by step. 0 done, 1 a step failed, 2 blocked before anything was written."""
    lucy_config.use_tmux()
    before = read_record()
    rec = json.loads(json.dumps(before))
    ctx.out(f"LucyTop {checkout_version(ctx.run)} from {REPO}" + ("  (check only: nothing is changed)" if ctx.check else ""))
    if not step_preflight(ctx, rec) or not step_tools(ctx, rec):
        return 2
    lucy_config.use_tmux()
    for step in (step_data, step_settings, step_venv, step_commands, step_swift, step_service, step_linger, step_access, step_providers, step_model, step_dependencies, step_seed):
        step(ctx, rec)
    if not ctx.failed:
        step_verify(ctx, rec)
    step_record(ctx, rec, before)
    return 1 if ctx.failed else 0


# Upgrade and uninstall -----------------------------------------------------------------------------------------------

def upgrade(ctx, door="cli"):
    """After git pull: refresh the private environment when the dependencies changed, rebuild changed Swift helpers,
    restart the collector service, record the new version."""
    before = read_record()
    if not before:
        ctx.line(FAILED, "LucyTop is not installed here (no install.json); run ./install.sh")
        return 1
    rec = json.loads(json.dumps(before))
    ctx.out(f"Upgrading LucyTop {before.get('version', '?')} -> {checkout_version(ctx.run)}")
    lucy_config.use_tmux()
    if not step_backup(ctx, rec):
        return 1
    step_settings(ctx, rec)
    step_venv(ctx, rec)
    import lucytop.knowledge.library as library
    if not ctx.check and library.path().is_file():
        library.connect().close()   # additive index migration, after the verified backup
    step_commands(ctx, rec, upgrade=True)
    step_swift(ctx, rec)
    if ctx.mac and not ctx.check:
        prune_helpers(ctx)
    step_model(ctx, rec)
    step_seed(ctx, rec, door)
    if service_record(rec):
        import lucytop.plane.service as lucy_service
        with _label(service_record(rec).get("label")):
            if lucy_service.disabled():
                ctx.line(OK, "collector service is off (lucytop.py --collector on turns it on)")
            else:
                message = lucy_service.restart(run=ctx.run, platform=ctx.platform, python=stable_python())
                ctx.line(FAILED if message.startswith("Failed") else CHANGED, f"collector service: {message}")
    rec.update(version=checkout_version(ctx.run), python=venv_or_current())
    if rec != before:
        lucy_config.write_private(record_path(), json.dumps(rec, indent=1, sort_keys=True)+"\n")
    ctx.out("Reattach to pick up the new code: quit LucyTop's panes (or tmux detach) and run lucytop")
    return 1 if ctx.failed else 0


class _label:
    """Act on the recorded service label, whatever LUCYTOP_COLLECTOR_LABEL says now (never the owner's other one)."""

    def __init__(self, value):   # note: sets os.environ for the duration (also from Control's pool, during u)
        self.value, self.saved = value, None

    def __enter__(self):
        self.saved = os.environ.get("LUCYTOP_COLLECTOR_LABEL")
        if self.value:
            os.environ["LUCYTOP_COLLECTOR_LABEL"] = self.value

    def __exit__(self, *exc):
        if self.saved is None:
            os.environ.pop("LUCYTOP_COLLECTOR_LABEL", None)
        else:
            os.environ["LUCYTOP_COLLECTOR_LABEL"] = self.saved


def purge_refusal(folder, rec):
    """Why --purge must not delete folder, or None: only a real (not symlinked) LucyTop data folder, never HOME or above."""
    home = Path(os.path.expanduser("~")).resolve()
    if folder.is_symlink():
        return f"{folder} is a symlink"
    real = folder.resolve()
    if real == Path(real.anchor) or real == home or home.is_relative_to(real):
        return f"{folder} is your home folder or one of its parents"
    if rec.get("data_dir") and Path(rec["data_dir"]) != folder:
        return f"install.json names another data folder ({rec['data_dir']})"
    if not ((folder/"install.json").exists() or (folder/"state.sqlite3").exists()):
        return f"{folder} does not look like a LucyTop data folder (no install.json or state.sqlite3)"
    return None


def _uses(python_path, venv):
    return bool(python_path) and (str(python_path)+os.sep).startswith(str(venv)+os.sep)


def venv_warnings(ctx, rec, venv):
    """Commands LucyTop did not record that still run the environment about to be removed: warn, never touch."""
    import lucytop.plane.access as lucy_access
    import lucytop.plane.service as lucy_service
    unit = lucy_service.unit_path(ctx.platform)
    try:
        text = unit.read_text(errors="replace") if unit.exists() and not service_record(rec) else ""
    except OSError:
        text = ""
    if str(venv) in text:
        ctx.line(OK, f"warning: {unit} runs {venv}; run lucytop.py --collector on to point it at another Python")
    if not rec.get("access"):
        for what, python in lucy_access.interpreters().items():
            if _uses(python, venv):
                ctx.line(OK, f"warning: Claude Code access ({what}) runs {python}; run lucytop.py --claude-access off, then on")


def system_python(avoid):
    """What ensure() settles on once the folder avoid (the private environment) is gone: LUCY_PYTHON, else the first
    usable python3 on PATH, else this interpreter (unless it runs from avoid or install.sh's temporary one)."""
    import lucytop.core.python as lucy_python
    preferred = os.environ.get("LUCY_PYTHON")
    for path in ([shutil.which(preferred)] if preferred else []) + [lucy_python.find()]:
        if path and not _uses(os.path.realpath(path), os.path.realpath(avoid)):
            return path
    base = getattr(sys, "_base_executable", None) or sys.executable
    return base if os.path.exists(base) and not lucy_python.temporary() else sys.executable


def restore_service(ctx, rec):
    """Put the owner's pre-existing service back on the command it had before install; when that interpreter is gone,
    on the system Python instead of the private environment about to be deleted. The service is never removed."""
    import lucytop.plane.service as lucy_service
    prev = rec["service_previous"]
    command = [str(a) for a in prev.get("argv") or []]
    with _label(prev.get("label")):
        if not command or not lucy_service.unit_path(ctx.platform).exists():
            ctx.line(OK, f"left the collector service {prev.get('label')} (its file is gone or nothing was recorded)")
            return
        if not os.path.exists(command[0]):
            command[0] = system_python(lucy_config.venv_dir())
            ctx.out(f"    {prev['argv'][0]} no longer exists; the service runs {command[0]} instead")
        if lucy_service.program(ctx.platform) == command:
            ctx.line(OK, f"collector service {prev.get('label')} already runs {command[0]}")
            return
        message = lucy_service.install(run=ctx.run, platform=ctx.platform, command=command)
    ctx.line(FAILED if message.startswith("Failed") else CHANGED, f"collector service put back on {command[0]}: {message}")


def uninstall(ctx, purge=False, typed=None):
    """Reverse what install.json lists: collector service, Claude Code access (only if install turned it on), links
    (putting back what they replaced), the private environment and user-space toolchain it created. The data folder
    stays unless purge, a LucyTop data folder, and the owner types `delete`."""
    rec = read_record()
    folder = lucy_config.data_dir()
    if purge:
        if not folder.exists():
            ctx.line(OK, f"no data folder at {folder}; nothing to purge")
            purge = False
        else:
            why = purge_refusal(folder, rec)
            if why:
                ctx.line(FAILED, f"--purge refused: {why}; nothing changed")
                return 1
            typed = typed or _input
            if (typed(f"  Type delete to remove {folder} and everything in it: ") or "").strip() != "delete":
                ctx.line(FAILED, "purge needs the typed word delete; nothing changed")
                return 1
    if not rec:
        ctx.line(OK, "nothing recorded as installed (no install.json)")
    if rec.get("service"):
        import lucytop.plane.service as lucy_service
        with _label(rec["service"].get("label")):
            message = lucy_service.remove(run=ctx.run, platform=ctx.platform)
            if not purge and not message.startswith("Failed"):
                lucy_service.set_disabled(True)   # LucyTop will not put the login service back on its next launch
        ctx.line(FAILED if message.startswith("Failed") else CHANGED, f"collector service: {message}")
    elif rec.get("service_previous"):
        restore_service(ctx, rec)
    if rec.get("access"):
        import lucytop.plane.access as lucy_access
        message = lucy_access.off()
        ctx.line(FAILED if message.startswith("Error") else CHANGED, f"Claude Code access: {message}")
    for key, entry in owned_links(rec).items():
        link = Path(key)
        if link.is_symlink() and Path(os.path.realpath(link)).is_relative_to(REPO.resolve()):
            link.unlink()
            if entry.get("previous"):
                link.symlink_to(entry["previous"])
                ctx.line(CHANGED, f"put back {link} -> {entry['previous']}")
            elif entry.get("backup") and Path(entry["backup"]).exists():
                os.replace(entry["backup"], link)
                ctx.line(CHANGED, f"put back {link} (the file it replaced)")
            else:
                ctx.line(CHANGED, f"removed {link}")
        else:
            ctx.line(OK, f"left {link} (no longer this checkout's link)")
    for key in rec.get("links_kept", []):
        ctx.line(OK, f"left {key} (it was there before install)")
    for key, label in (("venv", "private environment"), ("tools", "user-space toolchain")):
        where = rec.get(key)
        where = where.get("dir") if isinstance(where, dict) else where
        if where and Path(where).is_dir() and Path(where).resolve().is_relative_to(folder.resolve()):
            if key == "venv":
                venv_warnings(ctx, rec, Path(where))
            shutil.rmtree(where)
            ctx.line(CHANGED, f"removed the {label} {where}")
    if purge:
        try:
            shutil.rmtree(folder)
        except OSError as exc:
            ctx.line(FAILED, f"could not delete {folder}: {exc}")
        else:
            ctx.line(CHANGED if not folder.exists() else FAILED, f"deleted the data folder {folder}" if not folder.exists()
                     else f"{folder} is still there")
    else:
        record_path().unlink(missing_ok=True)
        ctx.line(OK, f"kept your data in {folder} (--uninstall --purge deletes it)")
    if rec.get("installed", {}).get("brew"):
        ctx.out(f"    Homebrew packages it installed stay (shared): brew uninstall {' '.join(rec['installed']['brew'])}")
    return 1 if ctx.failed else 0


# Control (F8) and the command line -----------------------------------------------------------------------------------

def status(run=None):
    """For Lucy Control's Install row (on its pool): installed version, checkout version, whether they differ."""
    rec = read_record()
    now = checkout_version(run)
    return {"installed": bool(rec), "version": rec.get("version"), "checkout": now,
            "behind": bool(rec) and rec.get("version") != now}


def quiet_upgrade():
    """--upgrade from Lucy Control: no questions, output collected into one message."""
    lines = []
    code = upgrade(Ctx(yes=True, out=lines.append, answer=None), door="control")
    tail = [l for l in lines if l.startswith((CHANGED, FAILED))]
    return ("Upgraded" if code == 0 else "Upgrade had problems") + (": " + " · ".join(l[2:] for l in tail[:3]) if tail else "")


def add_flags(parser):
    parser.add_argument("--install", action="store_true", help="Install LucyTop for this user (never sudo); with --check only report, with --yes accept the defaults")
    parser.add_argument("--check", action="store_true", help="With --install: report what would change and change nothing")
    parser.add_argument("--yes", action="store_true", help="With --install/--upgrade: accept the defaults (Claude Code access stays off)")
    parser.add_argument("--upgrade", action="store_true", help="After git pull: refresh the environment, rebuild Swift if changed, restart the collector")
    parser.add_argument("--uninstall", action="store_true", help="Remove what --install put in place; your data folder stays")
    parser.add_argument("--purge", action="store_true", help="With --uninstall: also delete the data folder (asks you to type delete)")


def wanted(args):
    return args.install or args.upgrade or args.uninstall


def run_cli(args):
    ctx = Ctx(yes=args.yes, check=args.check)
    if args.install:
        return install(ctx)
    if args.upgrade:
        return upgrade(ctx)
    return uninstall(ctx, purge=args.purge)
