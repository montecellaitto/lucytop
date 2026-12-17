"""--install / --upgrade / --uninstall and install.sh (Task 15). Every test runs under a scratch HOME and a scratch PATH
of fakes (tmux, swiftc, brew, apt, claude, codex, gemini, sudo); launchctl, systemctl, git, venv, pip and swiftc go
through a fake runner. A `sudo` on PATH or in the runner fails the test: the installer never uses sudo. No network:
provider probes hit a local fake HTTP server, micromamba and curl are fakes."""
import hashlib
import http.server
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

import lucytop.core.config as lucy_config
import lucytop.core.install as inst
import lucytop.core.python as lucy_python
import lucytop.plane.access as lucy_access
import lucytop.plane.service as lucy_service

REPO = Path(inst.__file__).resolve().parents[3]
LABEL = "io.lucytop.collector.test"
SH = "#!/bin/sh\n"


def script(folder, name, body):
    path = folder/name
    path.write_text(SH+body)
    path.chmod(0o755)
    return path


def tree(root):
    """{relative path: (mtime_ns, content hash or link target)} for everything under root. SQLite's -shm index is left
    out: verify's read-only heartbeat read of the store (there since the seeds, plan 42 T12) refreshes it."""
    out = {}
    for folder, dirs, files in os.walk(root):
        for name in [n for n in dirs+files if not n.endswith(".sqlite3-shm")]:
            p = Path(folder)/name
            st = os.lstat(p)
            if p.is_symlink():
                what = "->"+os.readlink(p)
            elif p.is_file():
                what = hashlib.sha256(p.read_bytes()).hexdigest()
            else:
                what = "dir"
            out[str(p.relative_to(root))] = (st.st_mtime_ns, what)
    return out


class Runner:
    """The fake command runner: launchctl/systemctl state, venv and pip, swiftc, brew, the user-space toolchain, git,
    and the verify commands. Anything else (and any sudo or loginctl) fails the test."""

    def __init__(self, bin_dir, prefix):
        self.bin, self.prefix, self.calls, self.loaded, self.sha = bin_dir, prefix, [], set(), "abc1234"
        self.fail_pip = False
        self.packages = {"yaml": "6.0.3", "mcp": "1.27.0", "numpy": "2.3.0", "onnxruntime": "1.27.0", "tokenizers": "0.22.2"}

    def __call__(self, argv, timeout=None, env=None, **kw):
        argv = [str(a) for a in argv]
        self.calls.append(argv)
        tool = os.path.basename(argv[0])
        assert tool not in ("sudo", "loginctl"), f"the installer ran {argv}"
        assert timeout is None or timeout > 0
        if tool == "git":
            return done(self.sha+"\n")
        if tool == "launchctl":
            target = argv[-1].rsplit("/", 1)[-1]
            if argv[1] == "bootstrap":
                self.loaded.add(Path(argv[-1]).stem)
            elif argv[1] == "bootout":
                self.loaded.discard(target)
            elif argv[1] in ("print", "kickstart"):
                return done(code=0 if target in self.loaded else 113)
            return done()
        if tool == "systemctl":
            unit = argv[-1].removesuffix(".service")
            if "enable" in argv:
                self.loaded.add(unit)
            elif "disable" in argv:
                self.loaded.discard(unit)
            elif "is-active" in argv or "restart" in argv:
                return done(code=0 if unit in self.loaded else 3)
            return done()
        if tool == "brew":
            if argv[1:] == ["--prefix"]:
                return done(str(self.prefix)+"\n")
            if argv[1] == "install":
                script(self.bin, "tmux", "exit 0\n")
                return done()
        if tool in ("tmux", "swiftc", "claude") and argv[1:] in (["-V"], ["--version"]):
            return done(f"{tool} 9.9-fake\n")
        if argv[1:3] == ["-B", "-c"]:   # the --check package probe: {module: version or null}
            mods = [a.split("=", 1)[1] for a in argv[4:]]
            return done(json.dumps({m: self.packages.get(m) for m in mods})+"\n")
        if tool == "swiftc":
            Path(argv[argv.index("-o")+1]).write_text("binary")
            return done()
        if tool == "bash" and "--user-tools" in argv:
            env_bin = Path(env["LUCYTOP_TOOLS_DIR"])/"env"/"bin"
            env_bin.mkdir(parents=True)
            for name in ("tmux", "python3"):
                script(env_bin, name, "exit 0\n")
            return done()
        if argv[1:3] == ["-m", "venv"]:
            vbin = Path(argv[3])/"bin"
            vbin.mkdir(parents=True)
            script(vbin, "python3", f'exec "{sys.executable}" "$@"\n')
            return done()
        if argv[1:3] == ["-m", "pip"]:
            return done(code=1 if self.fail_pip else 0)
        if argv[1] == "-c" and argv[2].startswith("import "):
            return done()
        if argv[1] in (str(REPO/"lazy"), str(REPO/"lucytop.py")):
            return done("ok\n")
        raise AssertionError(f"unexpected command {argv}")

    def ran(self, tool, *words):
        return [c for c in self.calls if os.path.basename(c[0]) == tool and all(w in c for w in words)]


def done(out="", code=0):
    return subprocess.CompletedProcess([], code, out, "")


@pytest.fixture
def box(tmp_path, monkeypatch):
    """Scratch HOME (from conftest), a PATH of fakes only, the test collector label, a fake runner."""
    home = Path(os.environ["HOME"])
    bin_dir = tmp_path/"bin"
    bin_dir.mkdir()
    marker = tmp_path/"SUDO-WAS-CALLED"
    script(bin_dir, "sudo", f'echo "$@" > "{marker}"\nexit 1\n')
    for name in ("tmux", "swiftc"):
        script(bin_dir, name, "exit 0\n")
    prefix = tmp_path/"brew-prefix"
    prefix.mkdir()
    monkeypatch.setenv("PATH", str(bin_dir))
    monkeypatch.setenv("LUCYTOP_COLLECTOR_LABEL", LABEL)
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    lucy_config.reset()
    pin(monkeypatch, "ab"*32)

    class Box:
        pass
    b = Box()
    b.home, b.bin, b.marker, b.prefix, b.run = home, bin_dir, marker, prefix, Runner(bin_dir, prefix)
    b.lines = []

    def ctx(**kw):
        b.lines = []
        kw.setdefault("platform", "darwin")
        kw.setdefault("wait", 0)
        kw.setdefault("answer", None)
        return inst.Ctx(run=b.run, out=b.lines.append, **kw)
    b.ctx = ctx
    yield b
    assert not marker.exists(), "sudo was called"
    lucy_config.reset()


def pin(monkeypatch, digest):
    """Pin (or clear) the micromamba sha256 for every platform in the loaded config."""
    base = lucy_config.base(lucy_config.MAIN)
    install = dict(base["install"])
    install["toolchain"] = dict(install["toolchain"], sha256={k: digest for k in install["toolchain"]["sha256"]})
    monkeypatch.setitem(base, "install", install)


def data():
    return lucy_config.data_dir()


def venv_py():
    return Path(lucy_python.venv_python(str(lucy_config.venv_dir())))


def marks(lines):
    return [l[0] for l in lines if not l.startswith(" ") and l[:1] in "✓→✗"]


# Whole install --------------------------------------------------------------------------------------------------------

def test_whole_install_on_scratch_home(box):
    before_repo = subprocess.run(["/usr/bin/git", "-C", str(REPO), "status", "--porcelain"], capture_output=True, text=True).stdout
    assert inst.install(box.ctx(yes=True)) == 0, box.lines
    rec = json.loads(inst.record_path().read_text())
    assert rec["version"] == "0.2.0 (abc1234)" and rec["checkout"] == str(REPO) and rec["data_dir"] == str(data())
    for name, target in (("lucytop", "lucytop.py"), ("lazy", "lazy")):
        link = box.home/".local/bin"/name
        assert link.is_symlink() and os.readlink(link) == str(REPO/target)
        assert os.access(link, os.X_OK), f"{target} is not executable: the {name} command would not run"
        assert str(link) in rec["links"]
    assert venv_py().exists() and rec["venv"] == str(lucy_config.venv_dir())
    assert box.run.ran("python3", "-m", "pip") or [c for c in box.run.calls if c[1:3] == ["-m", "pip"]]
    plist = box.home/"Library/LaunchAgents"/f"{LABEL}.plist"
    assert plist.exists() and rec["service"] == {"label": LABEL, "file": str(plist)}
    import plistlib
    assert plistlib.loads(plist.read_bytes())["ProgramArguments"][0] == str(venv_py())
    assert LABEL in box.run.loaded and "io.lucytop.collector" not in box.run.loaded
    assert {Path(c[c.index("-o")+1]).parent for c in box.run.ran("swiftc")} == {lucy_config.bin_dir()}
    assert set(rec["swift"]) == set(inst.SWIFT)
    assert not rec.get("access")
    assert all(not str(c[-1]).startswith("/") or str(c[-1]).startswith((str(box.home), str(REPO), "gui/"))
               or c[0] == "git" for c in box.run.calls if c[0] not in ("git",))
    assert (data()/"install.json").stat().st_mode & 0o077 == 0 and data().stat().st_mode & 0o077 == 0
    assert (data()/"collector.log").stat().st_mode & 0o077 == 0   # made private before launchd appends to it
    assert marks(box.lines) and set(marks(box.lines)) <= {"✓", "→"}
    after_repo = subprocess.run(["/usr/bin/git", "-C", str(REPO), "status", "--porcelain"], capture_output=True, text=True).stdout
    assert after_repo == before_repo, "the install wrote into the checkout"


def test_second_run_is_all_ticks_and_changes_no_file(box):
    assert inst.install(box.ctx(yes=True)) == 0
    snap, calls = tree(box.home), len(box.run.calls)
    assert inst.install(box.ctx(yes=True)) == 0, box.lines
    assert set(marks(box.lines)) == {"✓"}, box.lines
    assert tree(box.home) == snap
    later = box.run.calls[calls:]
    assert not [c for c in later if c[1:3] in (["-m", "venv"], ["-m", "pip"]) or os.path.basename(c[0]) == "swiftc"
                or "bootstrap" in c]


def test_check_changes_nothing(box):
    snap = tree(box.home)
    assert inst.install(box.ctx(check=True, yes=True)) == 0, box.lines
    assert tree(box.home) == snap
    assert any("would" in l for l in box.lines)
    for c in box.run.calls:
        if c[1:] == ["--version"]:
            continue   # the dependency report reads swiftc's version; it never compiles under --check
        assert c[1:3] not in (["-m", "venv"], ["-m", "pip"]) and os.path.basename(c[0]) not in ("swiftc", "brew", "bash")
        assert not {"bootstrap", "bootout", "enable", "install"} & set(c), c


def test_yes_never_turns_on_claude_access(box):
    log = box.home/"claude-calls"
    script(box.bin, "claude", f'echo "$@" >> "{log}"\n')
    assert inst.install(box.ctx(yes=True)) == 0
    assert not log.exists() and not (box.home/".claude"/"settings.json").exists()
    assert not lucy_access.status()["server"]
    assert any("Claude Code access: off" in l for l in box.lines)


def test_claude_access_only_on_an_explicit_yes(box, monkeypatch):
    calls = []
    monkeypatch.setattr(lucy_access, "status", lambda: {"cli": True, "server": False, "hook": False})
    monkeypatch.setattr(lucy_access, "on", lambda python=None: calls.append("on") or "on done")
    monkeypatch.setattr(lucy_access, "off", lambda: calls.append("off") or "off done")
    assert inst.install(box.ctx(answer=lambda q: "")) == 0   # Enter everywhere: the defaults; access defaults to no
    assert calls == []
    assert inst.install(box.ctx(answer=lambda q: "y" if "Claude Code" in q else "")) == 0
    assert calls == ["on"] and json.loads(inst.record_path().read_text())["access"] is True
    assert inst.uninstall(box.ctx()) == 0
    assert calls == ["on", "off"]


def test_no_terminal_and_no_yes_asks_nothing_and_runs_nothing(box):
    assert inst.install(box.ctx()) == 0
    assert not box.run.ran("launchctl", "bootstrap") and not (box.home/"Library/LaunchAgents").exists()
    assert any("collector service left off" in l for l in box.lines)


# Uninstall ------------------------------------------------------------------------------------------------------------

def test_uninstall_reverses_exactly_the_record(box):
    other = box.home/".local/bin"
    other.mkdir(parents=True)
    (other/"mine").symlink_to("/bin/echo")
    assert inst.install(box.ctx(yes=True)) == 0
    (data()/"notes.txt").write_text("keep me")
    assert inst.uninstall(box.ctx()) == 0, box.lines
    assert not (other/"lucytop").exists() and not (other/"lazy").is_symlink()
    assert (other/"mine").is_symlink()
    assert not lucy_config.venv_dir().exists()
    assert not (box.home/"Library/LaunchAgents"/f"{LABEL}.plist").exists() and LABEL not in box.run.loaded
    assert not inst.record_path().exists() and (data()/"notes.txt").read_text() == "keep me"
    assert lucy_service.disabled()


def test_uninstall_acts_on_the_recorded_label_only(box, monkeypatch):
    assert inst.install(box.ctx(yes=True)) == 0
    monkeypatch.delenv("LUCYTOP_COLLECTOR_LABEL")   # a later shell without the test label
    assert inst.uninstall(box.ctx()) == 0
    touched = [c for c in box.run.calls if os.path.basename(c[0]) == "launchctl" and c[1] == "bootout"]
    assert touched and all(c[-1].endswith("/"+LABEL) for c in touched)
    assert os.environ.get("LUCYTOP_COLLECTOR_LABEL") is None


def test_uninstall_leaves_a_link_that_now_points_elsewhere(box):
    assert inst.install(box.ctx(yes=True)) == 0
    lazy = box.home/".local/bin/lazy"
    lazy.unlink()
    lazy.symlink_to("/bin/echo")
    assert inst.uninstall(box.ctx()) == 0
    assert os.readlink(lazy) == "/bin/echo"


def test_purge_needs_the_typed_word(box):
    assert inst.install(box.ctx(yes=True)) == 0
    snap = tree(box.home)
    assert inst.uninstall(box.ctx(yes=True), purge=True, typed=lambda prompt: "yes") == 1
    assert tree(box.home) == snap and any("delete" in l for l in box.lines)
    assert inst.uninstall(box.ctx(), purge=True, typed=lambda prompt: "delete") == 0
    assert not data().exists() and not (box.home/".local/bin/lucytop").exists()


# Upgrade --------------------------------------------------------------------------------------------------------------

def test_upgrade_refreshes_changed_deps_keeps_swift_restarts_collector(box, monkeypatch):
    assert inst.install(box.ctx(yes=True)) == 0
    first = len(box.run.calls)
    box.run.sha = "def5678"
    assert inst.upgrade(box.ctx(yes=True)) == 0, box.lines
    later = box.run.calls[first:]
    assert not [c for c in later if c[1:3] == ["-m", "pip"]], "unchanged deps re-installed"
    assert not [c for c in later if os.path.basename(c[0]) == "swiftc"], "unchanged Swift rebuilt"
    assert [c for c in later if c[:3] == ["launchctl", "kickstart", "-k"] and c[-1].endswith("/"+LABEL)], "collector not restarted"
    assert not [c for c in later if "bootstrap" in c or "bootout" in c], "plist unchanged: kickstart, not bootout+bootstrap"
    assert json.loads(inst.record_path().read_text())["version"] == "0.2.0 (def5678)"
    monkeypatch.setattr(inst, "dependencies", lambda: ["PyYAML", "mcp", "newdep"])
    first = len(box.run.calls)
    assert inst.upgrade(box.ctx(yes=True)) == 0
    assert [c for c in box.run.calls[first:] if c[1:3] == ["-m", "pip"] and "newdep" in c]


def test_upgrade_without_install_says_so(box):
    assert inst.upgrade(box.ctx(yes=True)) == 1
    assert "not installed" in box.lines[0]


def test_failed_pip_reports_and_exits_1(box):
    box.run.fail_pip = True
    assert inst.install(box.ctx(yes=True)) == 1
    assert any(l.startswith("✗") and "failed" in l for l in box.lines)


# Missing tools --------------------------------------------------------------------------------------------------------

def test_no_tmux_no_brew_no_consent_writes_nothing(box):
    (box.bin/"tmux").unlink()
    snap = tree(box.home)
    assert inst.install(box.ctx()) == 2
    assert tree(box.home) == snap
    assert any(l.startswith("✗") and "tmux is required" in l for l in box.lines)


def test_no_tmux_takes_the_user_space_toolchain(box):
    (box.bin/"tmux").unlink()
    assert inst.install(box.ctx(yes=True)) == 0, box.lines
    tools = lucy_config.tools_dir()
    call = box.run.ran("bash", "--user-tools")
    assert call and call[0][1] == str(inst.INSTALL_SH)
    assert lucy_config.tmux() == str(tools/"env/bin/tmux")
    rec = json.loads(inst.record_path().read_text())
    assert rec["tools"]["dir"] == str(tools)
    assert inst.uninstall(box.ctx()) == 0 and not tools.exists()


def test_user_space_toolchain_gets_its_url_from_config(box, monkeypatch):
    (box.bin/"tmux").unlink()
    seen = {}
    real = box.run.__call__

    def spy(argv, timeout=None, env=None, **kw):
        if "--user-tools" in [str(a) for a in argv]:
            seen.update(env)
        return real(argv, timeout=timeout, env=env, **kw)
    ctx = box.ctx(yes=True)
    ctx.run = spy
    assert inst.install(ctx) == 0
    version = lucy_config.get("install.toolchain.version")
    assert seen["LUCYTOP_MICROMAMBA_URL"].startswith(f"https://github.com/mamba-org/micromamba-releases/releases/download/{version}/micromamba-")
    assert seen["LUCYTOP_MICROMAMBA_SHA256"] == "ab"*32
    assert "tmux=" in seen["LUCYTOP_TOOL_PACKAGES"] and "python=" in seen["LUCYTOP_TOOL_PACKAGES"] and seen["LUCYTOP_CHANNEL"] == "conda-forge"
    assert int(seen["LUCYTOP_TOOL_TIMEOUT"]) > 0 and int(seen["LUCYTOP_CONNECT_TIMEOUT"]) > 0 and int(seen["LUCYTOP_DOWNLOAD_TIMEOUT"]) > 0


def test_no_tmux_brew_writable_installs_with_brew(box):
    (box.bin/"tmux").unlink()
    script(box.bin, "brew", "exit 0\n")
    assert inst.install(box.ctx(yes=True)) == 0, box.lines
    assert box.run.ran("brew", "install", "tmux") and not box.run.ran("bash", "--user-tools")


def test_brew_prefix_not_writable_is_not_used(box):
    (box.bin/"tmux").unlink()
    script(box.bin, "brew", "exit 0\n")
    box.prefix.chmod(0o555)
    try:
        assert inst.install(box.ctx(yes=True)) == 0
    finally:
        box.prefix.chmod(0o755)
    assert not box.run.ran("brew", "install") and box.run.ran("bash", "--user-tools")


@pytest.mark.parametrize("manager,line", [("apt", "sudo apt install tmux"), ("dnf", "sudo dnf install tmux"),
                                          ("pacman", "sudo pacman -S tmux"), ("zypper", "sudo zypper install tmux")])
def test_linux_system_packages_are_only_printed(box, monkeypatch, manager, line):
    monkeypatch.setattr(sys, "platform", "linux")
    (box.bin/"tmux").unlink()
    script(box.bin, manager, f'echo ran > "$HOME/{manager}-RAN"\nexit 1\n')
    assert inst.install(box.ctx(platform="linux")) == 2
    assert any(line in l for l in box.lines), box.lines
    assert inst.managers("linux") == [manager]
    assert not box.run.ran(manager) and not (box.home/f"{manager}-RAN").exists()


# Linux ----------------------------------------------------------------------------------------------------------------

def test_linux_install_uses_xdg_systemd_and_skips_swift(box, monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    assert inst.install(box.ctx(yes=True, platform="linux")) == 0, box.lines
    assert data() == box.home/".local/share/lucytop" and inst.record_path().exists()
    unit = box.home/".config/systemd/user"/f"{LABEL}.service"
    assert unit.exists() and str(venv_py()) in unit.read_text()
    assert box.run.ran("systemctl", "--user", "enable", "--now") and not box.run.ran("launchctl")
    assert not box.run.ran("swiftc") and any("Swift helpers: not used on Linux" in l for l in box.lines)
    text = "\n".join(box.lines)
    assert "loginctl enable-linger" in text and "xdg-open" in text and "/proc/asound" in text
    assert not (box.home/"Library").exists()
    assert inst.uninstall(box.ctx(platform="linux")) == 0
    assert not unit.exists() and box.run.ran("systemctl", "--user", "disable", "--now")


def test_data_dir_platform_defaults(monkeypatch):
    home = Path(os.environ["HOME"])
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    assert lucy_config.data_dir("darwin") == home/"Library/Application Support/LucyTop/Lazy"
    assert lucy_config.data_dir("linux") == home/".local/share/lucytop"
    monkeypatch.setenv("XDG_DATA_HOME", str(home/"xdg"))
    assert lucy_config.data_dir("linux") == home/"xdg/lucytop"
    assert lucy_config.data_dir("darwin") == home/"Library/Application Support/LucyTop/Lazy"   # macOS unchanged
    monkeypatch.setenv("XDG_DATA_HOME", "relative/ignored")
    assert lucy_config.data_dir("linux") == home/".local/share/lucytop"
    for plat in ("darwin", "linux"):   # the text reader (ensure, before PyYAML) gives the same answer
        assert Path(lucy_python.data_dir(plat)) == lucy_config.data_dir(plat)


def test_explicit_data_dir_wins(monkeypatch, tmp_path):
    cfg = tmp_path/"lucytop.yaml"
    text = (REPO/"config/lucytop.yaml").read_text().replace('  data_dir: ""', f'  data_dir: "{tmp_path}/mine"', 1)
    cfg.write_text(text)
    assert lucy_python.data_dir("linux", path=str(cfg)) == f"{tmp_path}/mine"
    paths = dict(lucy_config.base(lucy_config.MAIN)["paths"], data_dir=f"{tmp_path}/mine")
    monkeypatch.setitem(lucy_config.base(lucy_config.MAIN), "paths", paths)
    assert lucy_config.data_dir("darwin") == lucy_config.data_dir("linux") == tmp_path/"mine"


# ensure() and tmux ----------------------------------------------------------------------------------------------------

class Exec(Exception):
    pass


def test_ensure_prefers_the_private_environment(monkeypatch, tmp_path):
    venv = tmp_path/"venv"
    (venv/"bin").mkdir(parents=True)
    (venv/"bin"/"python3").write_text("")
    monkeypatch.setattr(lucy_python, "venv_dir", lambda path=None: str(venv))
    monkeypatch.setattr(lucy_python, "probe", lambda path: (3, 12, True))
    monkeypatch.delenv(lucy_python.GUARD, raising=False)

    def fake_exec(path, argv):
        raise Exec(path, argv)
    monkeypatch.setattr(lucy_python.os, "execv", fake_exec)
    with pytest.raises(Exec) as got:
        lucy_python.ensure("/x/lucytop.py")
    assert got.value.args[0] == str(venv/"bin"/"python3") and got.value.args[1][1:3] == ["-P", "/x/lucytop.py"]
    assert os.environ.pop(lucy_python.GUARD) == "1"
    monkeypatch.setattr(lucy_python.sys, "prefix", str(venv))   # already running in it
    lucy_python.ensure("/x/lucytop.py")
    monkeypatch.setattr(lucy_python.sys, "prefix", "/elsewhere")
    monkeypatch.setenv(lucy_python.GUARD, "1")   # re-exec'd once already: no loop
    lucy_python.ensure("/x/lucytop.py")


def test_ensure_without_a_venv_is_unchanged(monkeypatch, tmp_path):
    monkeypatch.setattr(lucy_python, "venv_dir", lambda path=None: str(tmp_path/"none"))
    monkeypatch.setattr(lucy_python.os, "execv", lambda *a: (_ for _ in ()).throw(Exec(a)))
    monkeypatch.delenv(lucy_python.GUARD, raising=False)
    lucy_python.ensure("/x/lucytop.py")   # the running interpreter is usable: returns, no re-exec


def test_tmux_setting_and_user_space_tmux(box, monkeypatch):
    assert lucy_config.tmux() == str(box.bin/"tmux")
    path = os.environ["PATH"]
    lucy_config.use_tmux()
    assert os.environ["PATH"] == path   # tmux on PATH: PATH untouched
    (box.bin/"tmux").unlink()
    assert lucy_config.tmux() == "tmux"
    local = lucy_config.tools_dir()/"env/bin"
    local.mkdir(parents=True)
    script(local, "tmux", "exit 0\n")
    assert lucy_config.tmux() == str(local/"tmux")
    lucy_config.use_tmux()
    assert os.environ["PATH"].split(os.pathsep)[0] == str(local)
    paths = dict(lucy_config.base(lucy_config.MAIN)["paths"], tmux="/opt/elsewhere/tmux")
    monkeypatch.setitem(lucy_config.base(lucy_config.MAIN), "paths", paths)
    assert lucy_config.tmux() == "/opt/elsewhere/tmux"


# LLM providers --------------------------------------------------------------------------------------------------------

class Handler(http.server.BaseHTTPRequestHandler):
    seen = []

    def do_GET(self):
        Handler.seen.append({"path": self.path, "auth": self.headers.get("Authorization"),
                             "length": self.headers.get("Content-Length")})
        if self.path.startswith("/slow"):
            time.sleep(3)
        body = json.dumps({"data": [{"id": "a"}, {"id": "b"}], "models": [{"name": "m"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        Handler.seen.append({"path": self.path, "post": True})
        self.send_response(500)
        self.end_headers()

    def log_message(self, *a):
        pass


@pytest.fixture
def server():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    srv.daemon_threads = True
    Handler.seen = []
    threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": .02}, daemon=True).start()   # quick shutdown()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()


def closed_port():
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def test_providers_detected_read_only(box, server):
    ran = box.home/"CLI-RAN"
    for name in ("codex", "gemini"):
        script(box.bin, name, f'echo "$0 $@" >> "{ran}"\n')
    entries = [{"name": "Claude Code", "cli": "claude"}, {"name": "Codex CLI", "cli": "codex"},
               {"name": "Gemini CLI", "cli": "gemini"},
               {"name": "Ollama", "cli": "ollama", "probe": f"{server}/api/tags", "count": "models"},
               {"name": "LM Studio", "probe": f"{server}/v1/models", "count": "data"},
               {"name": "vLLM", "probe": f"http://127.0.0.1:{closed_port()}/v1/models", "count": "data"}]
    got = {p["name"]: p for p in inst.detect_providers(entries, timeout=1, total=4)}
    assert not got["Claude Code"]["found"] and got["Codex CLI"]["found"] and got["Gemini CLI"]["found"]
    assert got["Ollama"]["found"] and "(1 models)" in got["Ollama"]["how"]
    assert got["LM Studio"]["found"] and "(2 models)" in got["LM Studio"]["how"]
    assert not got["vLLM"]["found"]
    assert not ran.exists(), "a provider CLI was run"
    assert Handler.seen and all(s.get("auth") is None and not s.get("post") and s.get("length") in (None, "0") for s in Handler.seen)


@pytest.mark.slow
@pytest.mark.serial
def test_provider_probes_are_bounded(server):
    entries = [{"name": f"slow{i}", "probe": f"{server}/slow{i}"} for i in range(4)]
    start = time.monotonic()
    got = inst.detect_providers(entries, timeout=1, total=1.5)
    assert time.monotonic()-start < 2.8
    assert not any(p["found"] for p in got)


def test_provider_table_is_data():
    table = lucy_config.load(inst.PROVIDERS)["providers"]
    names = {p["name"] for p in table}
    assert {"Claude Code", "Codex CLI", "Gemini CLI", "Ollama", "LM Studio server", "llama.cpp server", "vLLM"} <= names
    for p in table:
        if p.get("probe"):
            assert p["probe"].startswith("http://127.0.0.1:") and p["probe"].endswith(("/v1/models", "/api/tags"))
    src = Path(inst.__file__).read_text()
    assert "11434" not in src and "1234" not in src and "/v1/models" not in src


def test_install_records_providers(box, monkeypatch):
    monkeypatch.setattr(inst, "detect_providers", lambda: [
        {"name": "Ollama", "found": True, "how": "server 127.0.0.1:11434 (3 models)", "now": "n", "later": "l"},
        {"name": "Codex CLI", "found": False, "how": "", "now": "n", "later": "l"}])
    assert inst.install(box.ctx(yes=True)) == 0
    assert json.loads(inst.record_path().read_text())["providers"] == {"Ollama": "server 127.0.0.1:11434 (3 models)"}
    assert any("after Stage 3" in l for l in box.lines)


# F8 and the command line ----------------------------------------------------------------------------------------------

def test_status_for_control(box):
    assert inst.status(box.run) == {"installed": False, "version": None, "checkout": "0.2.0 (abc1234)", "behind": False}
    assert inst.install(box.ctx(yes=True)) == 0
    box.run.sha = "fff0000"
    got = inst.status(box.run)
    assert got["installed"] and got["version"] == "0.2.0 (abc1234)" and got["checkout"] == "0.2.0 (fff0000)" and got["behind"]


@pytest.mark.slow
def test_cli_install_check_writes_nothing(tmp_path):
    sys.path.insert(0, str(REPO/"tests"/"structure"))
    import structure_helpers as h
    home = tmp_path/"cli-home"
    home.mkdir()
    got = h.run([sys.executable, str(REPO/"lucytop.py"), "--install", "--check"], home, timeout=120)
    assert got.returncode == 0, got.stdout+got.stderr
    assert "check only" in got.stdout and "would" in got.stdout
    left = {str(p.relative_to(home)) for p in home.rglob("*")}
    assert left <= {".scratch-bin", ".scratch-bin/tmux"}, left


@pytest.mark.slow
def test_help_lists_the_install_flags(tmp_path):
    got = subprocess.run([sys.executable, str(REPO/"lucytop.py"), "--help"], capture_output=True, text=True, timeout=60,
                         env={**os.environ, "COLUMNS": "200"})
    for flag in ("--install", "--check", "--yes", "--upgrade", "--uninstall", "--purge"):
        assert flag in got.stdout


# install.sh -----------------------------------------------------------------------------------------------------------

FAKE_PY = r'''#!/bin/sh
case "$*" in
  *data_dir*) exit 1 ;;
  *version_info*) exit {ok} ;;
  *"import yaml"*) exit 0 ;;
esac
echo "$0 $*" >> "$HOME/HANDOVER"
exit 0
'''


@pytest.fixture
def shbox(tmp_path):
    home = tmp_path/"home"
    home.mkdir(exist_ok=True)
    bin_dir = tmp_path/"shbin"
    bin_dir.mkdir()
    marker = tmp_path/"SUDO-WAS-CALLED"
    script(bin_dir, "sudo", f'echo "$@" > "{marker}"\nexit 1\n')
    script(bin_dir, "python3", FAKE_PY.format(ok=1)[len(SH):])   # an old python3 (< 3.11)
    script(bin_dir, "curl", f'echo "$*" >> "{tmp_path}/REAL-CURL-BLOCKED"\nexit 7\n')   # never the network; fake_toolchain replaces it
    services = tmp_path/"SERVICE-MANAGER-CALLED"   # this PATH bypasses conftest's shims: launchctl/systemctl never real
    for tool in ("launchctl", "systemctl"):
        script(bin_dir, tool, f'echo "{tool} $*" >> "{services}"\nexit 1\n')
    env = {"HOME": str(home), "PATH": f"{bin_dir}:/usr/bin:/bin", "LUCYTOP_PY_DIRS": "", "TMPDIR": str(tmp_path),
           "LUCYTOP_COLLECTOR_LABEL": LABEL}

    class S:
        pass
    s = S()
    s.home, s.bin, s.env, s.tmp = home, bin_dir, env, tmp_path

    def run(*args, stdin=""):
        return subprocess.run(["/bin/bash", str(REPO/"install.sh"), *args], env=s.env, capture_output=True, text=True,
                              input=stdin, timeout=60, cwd=str(tmp_path))
    s.run = run
    yield s
    assert not marker.exists(), "install.sh called sudo"
    assert not services.exists(), "install.sh reached launchctl/systemctl: " + (services.read_text() if services.exists() else "")


def fake_toolchain(s, good_sum=True):
    """Fake curl (serves a fake micromamba and its .sha256) and the micromamba it serves (creates env/bin)."""
    mamba = s.tmp/"micromamba-src"
    mamba.write_text(SH+f'echo "$@" >> "{s.tmp}/MAMBA-ARGS"\n'+'prefix=""; while [ $# -gt 0 ]; do [ "$1" = "-p" ] && prefix="$2"; shift; done\n'
                     'mkdir -p "$prefix/bin"\n'
                     f'printf "%s\\n" "#!/bin/sh" "case \\"\\$*\\" in *version_info*|*\\"import yaml\\"*) exit 0;; esac" '
                     f'"echo \\"\\$0 \\$*\\" >> \\"\\$HOME/HANDOVER\\"" > "$prefix/bin/python3"\n'
                     'printf "#!/bin/sh\\nexit 0\\n" > "$prefix/bin/tmux"\nchmod 755 "$prefix/bin/python3" "$prefix/bin/tmux"\n')
    s.env["LUCYTOP_MICROMAMBA_SHA256"] = hashlib.sha256(mamba.read_bytes()).hexdigest() if good_sum else "0"*64
    script(s.bin, "curl", f'echo "$*" >> "{s.tmp}/CURL-ARGS"\nout=""; url=""\n'
                          'while [ $# -gt 0 ]; do case "$1" in -o) out="$2"; shift;; --proto|--proto-redir|--connect-timeout|--max-time) shift;; -*) ;; *) url="$1";; esac; shift; done\n'
                          f'echo "$url" >> "{s.tmp}/CURL-URLS"\ncp "{mamba}" "$out"\n')


@pytest.mark.slow
def test_install_sh_without_python_explains_and_writes_nothing(shbox):
    got = shbox.run("--check")
    assert got.returncode == 2, got.stdout+got.stderr
    text = got.stdout+got.stderr
    assert "No Python 3.11" in text and "never uses sudo" in text
    assert list(shbox.home.iterdir()) == []
    got = shbox.run()   # no terminal and no --yes: options printed, nothing downloaded
    assert got.returncode == 2 and list(shbox.home.iterdir()) == []


@pytest.mark.slow
def test_install_sh_hands_over_to_python(shbox):
    script(shbox.bin, "python3.12", FAKE_PY.format(ok=0)[len(SH):])
    got = shbox.run("--check", "--yes")
    assert got.returncode == 0, got.stdout+got.stderr
    handed = (shbox.home/"HANDOVER").read_text()
    assert f"{REPO}/lucytop.py --install --check --yes" in handed and "python3.12" in handed


@pytest.mark.slow
def test_install_sh_user_space_python_when_none_found(shbox):
    fake_toolchain(shbox)
    got = shbox.run("--yes")
    assert got.returncode == 0, got.stdout+got.stderr
    tools = shbox.home/"Library/Application Support/LucyTop/Lazy/tools"
    assert os.access(tools/"micromamba", os.X_OK) and (tools/"env/bin/tmux").exists()
    urls = (shbox.tmp/"CURL-URLS").read_text().split()
    version = lucy_config.get("install.toolchain.version")
    assert urls == [f"https://github.com/mamba-org/micromamba-releases/releases/download/{version}/micromamba-osx-arm64"
                    if os.uname().machine == "arm64" else urls[0]]   # one download: the checksum is pinned, never fetched
    curl = (shbox.tmp/"CURL-ARGS").read_text()
    for flag in ("--proto =https", "--proto-redir =https", "--tlsv1.2", "--connect-timeout 20", "--max-time 300"):
        assert flag in curl, flag
    args = (shbox.tmp/"MAMBA-ARGS").read_text()
    assert "conda-forge" in args and "python=3.12" in args and "tmux=3.5" in args
    assert f"{tools}/env/bin/python3 {REPO}/lucytop.py --install --yes" in (shbox.home/"HANDOVER").read_text()


@pytest.mark.slow
def test_install_sh_refuses_a_bad_checksum(shbox):
    fake_toolchain(shbox, good_sum=False)
    got = shbox.run("--yes")
    assert got.returncode != 0 and "checksum" in (got.stdout+got.stderr).lower()
    tools = shbox.home/"Library/Application Support/LucyTop/Lazy/tools"
    assert not (tools/"micromamba").exists() and not (tools/"env").exists()


@pytest.mark.slow
def test_install_sh_user_tools_mode(shbox):
    fake_toolchain(shbox)
    tools = shbox.tmp/"t"
    shbox.env.update(LUCYTOP_TOOLS_DIR=str(tools), LUCYTOP_MICROMAMBA_URL="https://example.invalid/micromamba-x",
                     LUCYTOP_TOOL_PACKAGES="tmux", LUCYTOP_CHANNEL="conda-forge")
    got = shbox.run("--user-tools", "--yes")
    assert got.returncode == 0, got.stdout+got.stderr
    assert (tools/"env/bin/tmux").exists() and "https://example.invalid/micromamba-x" in (shbox.tmp/"CURL-URLS").read_text()
    again = shbox.run("--user-tools", "--yes")   # idempotent: nothing downloaded again
    assert again.returncode == 0 and len((shbox.tmp/"CURL-URLS").read_text().split()) == 1


@pytest.mark.slow
def test_install_sh_linux_data_folder_is_xdg(shbox):
    fake_toolchain(shbox)
    shbox.env["LUCYTOP_UNAME_S"] = "Linux"
    shbox.env["LUCYTOP_UNAME_M"] = "x86_64"
    got = shbox.run("--yes")
    assert got.returncode == 0, got.stdout+got.stderr
    assert (shbox.home/".local/share/lucytop/tools/env/bin/tmux").exists()
    assert "micromamba-linux-64" in (shbox.tmp/"CURL-URLS").read_text()


MODEL, TOKENIZER = b"fake onnx bytes", b'{"fake": "tokenizer"}'


def pin_model(monkeypatch, model=None, tokenizer=None):
    """Pin (or clear) knowledge.models.minilm's sha256s in the loaded config (the repo pins the real MiniLM files)."""
    base = lucy_config.base(lucy_config.MAIN)
    knowledge = dict(base["knowledge"])
    models = dict(knowledge["models"])
    models["minilm"] = dict(models["minilm"], sha256_model=hashlib.sha256(model).hexdigest() if model else "",
                            sha256_tokenizer=hashlib.sha256(tokenizer).hexdigest() if tokenizer else "")
    knowledge["models"] = models
    monkeypatch.setitem(base, "knowledge", knowledge)


def downloader(box, served):
    """Wrap the fake runner: curl -o <file> <url> writes served[url-ending] (no network; anything else unchanged)."""
    inner, curls = box.run, []

    def run(argv, timeout=None, env=None, **kw):
        argv = [str(a) for a in argv]
        if os.path.basename(argv[0]) == "curl":
            assert timeout and timeout > 0 and "--max-time" in argv and argv[-1].startswith("https://")
            curls.append(argv)
            Path(argv[argv.index("-o")+1]).write_bytes(served["model" if argv[-1].endswith(".onnx") else "tokenizer"])
            return done()
        return inner(argv, timeout=timeout, env=env, **kw)
    run.calls, run.ran, run.loaded = inner.calls, inner.ran, inner.loaded
    box.run = run
    return curls


def test_install_model_step_asks_and_pins(box, monkeypatch):
    folder = data()/"models"/"minilm"
    curls = downloader(box, {"model": MODEL, "tokenizer": TOKENIZER})
    pin_model(monkeypatch, None, None)
    assert inst.install(box.ctx(yes=True)) == 0, box.lines   # empty pins: skipped, nothing asked
    assert any("knowledge model: not pinned — keyword-only" in l for l in box.lines) and not curls
    pin_model(monkeypatch, MODEL, None)   # one empty pin is still not pinned
    asked = []
    assert inst.install(box.ctx(answer=lambda q: asked.append(q) or "y")) == 0
    assert not curls and not [q for q in asked if "MiniLM" in q] and not folder.exists()
    pin_model(monkeypatch, MODEL, TOKENIZER)
    assert inst.install(box.ctx(yes=True)) == 0, box.lines   # --yes keeps the default: no
    assert not curls and not folder.exists() and any("knowledge model: not downloaded" in l for l in box.lines)
    assert inst.install(box.ctx(answer=lambda q: "")) == 0 and not curls   # Enter: the default, no
    assert inst.install(box.ctx(check=True, answer=lambda q: "y")) == 0 and not curls and not folder.exists()
    assert any("would" in l and "knowledge model" in l for l in box.lines)
    assert inst.install(box.ctx(answer=lambda q: "y" if "MiniLM" in q else "")) == 0, box.lines
    assert len(curls) == 2 and all(c[-1].startswith("https://") for c in curls)
    assert (folder/"model.onnx").read_bytes() == MODEL and (folder/"tokenizer.json").read_bytes() == TOKENIZER
    assert all((folder/n).stat().st_mode & 0o077 == 0 for n in ("model.onnx", "tokenizer.json"))
    assert not [p for p in folder.iterdir() if p.name not in ("model.onnx", "tokenizer.json")]   # no temp left behind
    assert any(l.startswith("→ knowledge model") for l in box.lines)
    assert inst.install(box.ctx(answer=lambda q: "y")) == 0 and len(curls) == 2   # hashes match: kept, not asked again
    assert any(l.startswith("✓ knowledge model") for l in box.lines)
    assert inst.upgrade(box.ctx(answer=lambda q: "y")) == 0 and len(curls) == 2   # --upgrade keeps matching files


def test_install_check_reports_the_embedder_switch(box, monkeypatch):
    """plan 35 T3: --check names the embedder and the library's open switch, read-only (never creates the library)."""
    import json
    import sqlite3
    pin_model(monkeypatch, None, None)
    assert inst.install(box.ctx(check=True)) == 0
    assert any("knowledge embedder: minilm; no switch open" in l for l in box.lines)
    assert not (data()/"knowledge.sqlite3").exists()
    data().mkdir(mode=0o700, parents=True, exist_ok=True)
    db = sqlite3.connect(data()/"knowledge.sqlite3")
    db.execute("CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT)")
    db.execute("INSERT INTO meta VALUES('embed.switch', ?)", (json.dumps({"action": 7, "state": "proposed", "moves": {"manual": "long"}}),))
    db.execute("INSERT INTO meta VALUES('embed.active', ?)", (json.dumps({"man": "long"}),))
    db.commit()
    db.close()
    box.lines.clear()
    assert inst.install(box.ctx(check=True)) == 0
    assert any("man on long" in l and "switch proposed: manual → long (Decision #7)" in l for l in box.lines), box.lines


def test_check_reports_every_dependency(box, monkeypatch):
    """The dependency inventory (docs/install-dependencies.md) under --check: Python packages imported with their
    versions, tool versions, tools present or absent, the loopback ollama, the MiniLM pin and free disk; nothing written,
    launchctl only read."""
    for name in ("leaf", "git", "curl", "claude"):
        script(box.bin, name, "exit 0\n")
    box.run.packages.update(onnxruntime=None, mcp=None)
    monkeypatch.setattr(inst, "tailscale_app", lambda: str(box.home/"no-Tailscale.app"))
    monkeypatch.setattr(inst, "ollama_probe_url", lambda: f"http://127.0.0.1:{closed_port()}/api/tags")
    snap = tree(box.home)
    assert inst.install(box.ctx(check=True)) == 0, box.lines
    assert tree(box.home) == snap
    text = "\n".join(box.lines)
    for want in ("PyYAML: present 6.0.3", "numpy: present 2.3.0", "tokenizers: present 0.22.2",
                 "onnxruntime: optional-absent", "mcp: missing",
                 "tmux: present tmux 9.9-fake", "swiftc: present swiftc 9.9-fake", "claude: present claude 9.9-fake",
                 "leaf: present", "git: present", "curl: present", "docker: optional-absent", "tailscale: optional-absent",
                 "man: optional-absent", "mandoc: optional-absent", "mdfind: optional-absent", "mdls: optional-absent",
                 "lsof: missing", "ollama server: optional-absent (nothing answers on 127.0.0.1",
                 "knowledge model minilm: optional-absent", "pinned to revision", "free disk:", "docs/install-dependencies.md"):
        assert want in text, (want, text)
    assert not [c for c in box.run.calls if os.path.basename(c[0]) == "launchctl" and c[1] != "print"]
    probes = [c for c in box.run.calls if c[1:2] in (["-V"], ["--version"]) or c[1:3] == ["-B", "-c"]]
    assert len(probes) == 4 and not [c for c in box.run.calls if os.path.basename(c[0]) in ("docker", "leaf", "curl") or c[1:2] == ["log"]]


def test_check_dependency_lines_only_under_check(box):
    assert inst.install(box.ctx(yes=True)) == 0
    assert not any("docs/install-dependencies.md" in l for l in box.lines)
    assert not [c for c in box.run.calls if c[1:2] in (["-V"], ["--version"]) or c[1:3] == ["-B", "-c"]]


def test_check_reports_minilm_present_and_pinned(box, monkeypatch):
    pin_model(monkeypatch, MODEL, TOKENIZER)
    folder = data()/"models"/"minilm"
    folder.mkdir(parents=True, mode=0o700)
    (folder/"model.onnx").write_bytes(MODEL)
    (folder/"tokenizer.json").write_bytes(TOKENIZER)
    monkeypatch.setattr(inst, "ollama_probe_url", lambda: f"http://127.0.0.1:{closed_port()}/api/tags")
    assert inst.install(box.ctx(check=True)) == 0
    assert any("knowledge model minilm: present, sha256 matches the pin" in l for l in box.lines), box.lines
    (folder/"model.onnx").write_bytes(b"tampered")
    assert inst.install(box.ctx(check=True)) == 0
    assert any("knowledge model minilm: missing" in l and "sha256 differs" in l for l in box.lines), box.lines


def test_ollama_embed_model_probe_is_loopback_only(server):
    url = f"{server}/api/tags"   # the fake answers models [{"name": "m"}]
    assert inst.ollama_models(url, 1) == ["m"]
    assert inst.has_model(["nomic-embed-text:latest"], "nomic-embed-text") and inst.has_model(["m"], "m")
    assert not inst.has_model(["nomic-embed-text-v2:latest"], "nomic-embed-text")
    assert inst.ollama_models(f"http://127.0.0.1:{closed_port()}/api/tags", 1) is None
    Handler.seen = []
    assert inst.ollama_models("http://192.0.2.1:11434/api/tags", 1) is None   # not loopback: never asked
    assert inst.ollama_models("https://example.com/api/tags", 1) is None and not Handler.seen


def test_check_reports_ollama_with_the_embedding_model(box, monkeypatch, server):
    monkeypatch.setattr(inst, "ollama_probe_url", lambda: f"{server}/api/tags")
    monkeypatch.setattr(inst, "embed_model_name", lambda: "m")
    assert inst.install(box.ctx(check=True)) == 0
    assert any("ollama server: present" in l and "m present" in l for l in box.lines), box.lines
    monkeypatch.setattr(inst, "embed_model_name", lambda: "nomic-embed-text")
    assert inst.install(box.ctx(check=True)) == 0
    assert any("ollama server: present" in l and "nomic-embed-text absent" in l for l in box.lines), box.lines


def test_check_reports_free_disk_against_the_caps(box, monkeypatch):
    monkeypatch.setattr(inst, "ollama_probe_url", lambda: f"http://127.0.0.1:{closed_port()}/api/tags")
    caps = inst.data_caps()
    assert caps == {"state.sqlite3": 2048, "knowledge.sqlite3": 2048, "world.sqlite3": 256, "Lazy databases": 512}
    monkeypatch.setattr(inst.shutil, "disk_usage", lambda p: (10 << 30, 9 << 30, 100 << 20))
    assert inst.install(box.ctx(check=True)) == 0
    assert any("free disk: 100 MB" in l and "below" in l and "4864 MB" in l for l in box.lines), box.lines


def test_probe_runner_is_bounded(tmp_path):
    slow = script(tmp_path, "slow", "sleep 30 &\nsleep 30\n")   # a child keeps the pipe open too
    start = time.monotonic()
    got = inst._probe([slow], timeout=0.5)
    assert got.returncode == 124 and time.monotonic()-start < 5
    assert inst._probe([tmp_path/"nowhere"], timeout=1).returncode == 127
    assert inst._probe(["/bin/echo", "hi"], timeout=5).stdout == "hi\n"


def test_install_model_hash_mismatch_keeps_nothing(box, monkeypatch):
    folder = data()/"models"/"minilm"
    curls = downloader(box, {"model": b"tampered", "tokenizer": TOKENIZER})
    pin_model(monkeypatch, MODEL, TOKENIZER)
    assert inst.install(box.ctx(answer=lambda q: "y" if "MiniLM" in q else "")) == 1
    assert curls and any(l.startswith("✗ knowledge model") and "sha256" in l for l in box.lines)
    assert not (folder/"model.onnx").exists() and not [p for p in folder.iterdir() if p.name.startswith(".")]


def test_install_model_temp_is_unpredictable_private_and_cleaned(box, monkeypatch):
    """The download goes to a mkstemp file (random name, created 0600 with O_EXCL before curl runs), never a
    predictable .<file>.<pid>.part; a runner that raises still leaves no temp behind."""
    folder, temps = data()/"models"/"minilm", []
    curls = downloader(box, {"model": MODEL, "tokenizer": TOKENIZER})
    inner = box.run

    def run(argv, timeout=None, env=None, **kw):
        if os.path.basename(str(argv[0])) == "curl":
            tmp = Path(str(argv[list(map(str, argv)).index("-o")+1]))
            temps.append((tmp, tmp.exists() and tmp.stat().st_mode & 0o777))
        return inner(argv, timeout=timeout, env=env, **kw)
    run.calls, run.ran, run.loaded = inner.calls, inner.ran, inner.loaded
    box.run = run
    pin_model(monkeypatch, MODEL, TOKENIZER)
    assert inst.install(box.ctx(answer=lambda q: "y" if "MiniLM" in q else "")) == 0, box.lines
    assert len(temps) == 2 and len(curls) == 2
    for tmp, mode in temps:
        assert tmp.parent == folder and mode == 0o600, (tmp, mode)
        assert tmp.name not in (f".model.onnx.{os.getpid()}.part", f".tokenizer.json.{os.getpid()}.part")
        assert not tmp.exists()
    (folder/"model.onnx").unlink()

    def boom(argv, timeout=None, env=None, **kw):
        if os.path.basename(str(argv[0])) == "curl":
            raise OSError("runner failed")
        return inner(argv, timeout=timeout, env=env, **kw)
    boom.calls, boom.ran, boom.loaded = inner.calls, inner.ran, inner.loaded
    box.run = boom
    with pytest.raises(OSError):
        inst.install(box.ctx(answer=lambda q: "y" if "MiniLM" in q else ""))
    assert sorted(p.name for p in folder.iterdir()) == ["tokenizer.json"]


# Review fixes (round 1) ------------------------------------------------------------------------------------------------

OTHER = "/elsewhere/LucyTop/lazy"


def test_foreign_link_is_never_replaced_under_yes(box):
    bin_dir = box.home/".local/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir/"lazy").symlink_to(OTHER)   # the owner's link to another checkout
    assert inst.install(box.ctx(yes=True)) == 0
    assert os.readlink(bin_dir/"lazy") == OTHER
    assert any("kept" in l and "--yes never replaces it" in l for l in box.lines)
    rec = json.loads(inst.record_path().read_text())
    assert str(bin_dir/"lazy") not in rec["links"] and str(bin_dir/"lucytop") in rec["links"]
    assert inst.upgrade(box.ctx(yes=True)) == 0   # F8 u: still never touched
    assert os.readlink(bin_dir/"lazy") == OTHER
    assert inst.uninstall(box.ctx()) == 0
    assert os.readlink(bin_dir/"lazy") == OTHER and not (bin_dir/"lucytop").exists()


def test_foreign_link_replaced_only_on_an_explicit_yes_and_put_back(box):
    bin_dir = box.home/".local/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir/"lazy").symlink_to(OTHER)
    (bin_dir/"lucytop").write_text("#!/bin/sh\necho mine\n")
    assert inst.install(box.ctx(answer=lambda q: "")) == 0   # Enter = the default: no
    assert os.readlink(bin_dir/"lazy") == OTHER and (bin_dir/"lucytop").read_text().endswith("mine\n")
    assert inst.install(box.ctx(answer=lambda q: "y" if "Replace" in q else "")) == 0
    assert os.readlink(bin_dir/"lazy") == str(REPO/"lazy") and os.readlink(bin_dir/"lucytop") == str(REPO/"lucytop.py")
    rec = json.loads(inst.record_path().read_text())
    assert rec["links"][str(bin_dir/"lazy")] == {"previous": OTHER}
    assert inst.uninstall(box.ctx()) == 0
    assert os.readlink(bin_dir/"lazy") == OTHER
    assert not (bin_dir/"lucytop").is_symlink() and (bin_dir/"lucytop").read_text().endswith("mine\n")


def test_link_already_pointing_here_is_kept_as_the_owners(box):
    bin_dir = box.home/".local/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir/"lazy").symlink_to(REPO/"lazy")
    assert inst.install(box.ctx(yes=True)) == 0
    rec = json.loads(inst.record_path().read_text())
    assert rec["links_kept"] == [str(bin_dir/"lazy")] and str(bin_dir/"lazy") not in rec["links"]
    assert inst.uninstall(box.ctx()) == 0
    assert os.readlink(bin_dir/"lazy") == str(REPO/"lazy")


def test_upgrade_recreates_only_missing_owned_links(box):
    assert inst.install(box.ctx(yes=True)) == 0
    lazy, top = box.home/".local/bin/lazy", box.home/".local/bin/lucytop"
    lazy.unlink()
    top.unlink()
    top.symlink_to(OTHER)   # the owner re-pointed it after install
    assert inst.upgrade(box.ctx(yes=True)) == 0
    assert os.readlink(lazy) == str(REPO/"lazy") and os.readlink(top) == OTHER


def test_pre_existing_venv_and_tools_are_never_owned(box):
    venv = lucy_config.venv_dir()
    (venv/"bin").mkdir(parents=True)
    script(venv/"bin", "python3", f'exec "{sys.executable}" "$@"\n')
    (box.bin/"tmux").unlink()
    env_bin = lucy_config.tools_dir()/"env/bin"
    env_bin.mkdir(parents=True)
    script(env_bin, "tmux", "exit 0\n")
    assert inst.install(box.ctx(yes=True)) == 0, box.lines
    rec = json.loads(inst.record_path().read_text())
    assert "venv" not in rec and "tools" not in rec
    assert not [c for c in box.run.calls if c[1:3] == ["-m", "venv"]] and not box.run.ran("bash", "--user-tools")
    assert inst.uninstall(box.ctx()) == 0
    assert (venv/"bin/python3").exists() and (env_bin/"tmux").exists()


def test_tools_env_created_by_install_is_owned(box):
    (box.bin/"tmux").unlink()
    lucy_config.tools_dir().mkdir(parents=True)   # the folder was there, the env was not
    (lucy_config.tools_dir()/"keep.txt").write_text("x")
    assert inst.install(box.ctx(yes=True)) == 0
    assert json.loads(inst.record_path().read_text())["tools"]["dir"] == str(lucy_config.tools_dir()/"env")
    assert inst.uninstall(box.ctx()) == 0
    assert not (lucy_config.tools_dir()/"env").exists() and (lucy_config.tools_dir()/"keep.txt").exists()


def test_no_pinned_checksum_means_no_download(box, monkeypatch):
    pin(monkeypatch, "")
    (box.bin/"tmux").unlink()
    assert inst.install(box.ctx(yes=True)) == 2
    assert not box.run.ran("bash", "--user-tools")
    assert any("no sha256 pinned" in l for l in box.lines)


def install_for_purge(box):
    assert inst.install(box.ctx(yes=True)) == 0
    return tree(box.home)


def test_purge_refuses_a_symlinked_data_folder(box, tmp_path):
    install_for_purge(box)
    folder = data()
    real = tmp_path/"real-data"
    os.replace(folder, real)
    folder.symlink_to(real)
    snap = tree(box.home)
    assert inst.uninstall(box.ctx(), purge=True, typed=lambda p: "delete") == 1
    assert tree(box.home) == snap and real.exists() and any("symlink" in l for l in box.lines)


@pytest.mark.parametrize("where", ["home", "root"])
def test_purge_refuses_home_and_root(box, monkeypatch, where):
    install_for_purge(box)
    target = str(box.home) if where == "home" else "/"
    paths = dict(lucy_config.base(lucy_config.MAIN)["paths"], data_dir=target)
    monkeypatch.setitem(lucy_config.base(lucy_config.MAIN), "paths", paths)
    (Path(target)/"install.json").exists() or None
    snap = tree(box.home)
    calls = []
    monkeypatch.setattr(inst.shutil, "rmtree", lambda *a, **k: calls.append(a))
    assert inst.uninstall(box.ctx(), purge=True, typed=lambda p: "delete") == 1
    assert calls == [] and tree(box.home) == snap
    assert any("refused" in l for l in box.lines)


def test_purge_refuses_a_folder_without_lucytop_markers(box, monkeypatch, tmp_path):
    other = tmp_path/"not-lucytop"
    other.mkdir()
    (other/"precious.txt").write_text("x")
    paths = dict(lucy_config.base(lucy_config.MAIN)["paths"], data_dir=str(other))
    monkeypatch.setitem(lucy_config.base(lucy_config.MAIN), "paths", paths)
    assert inst.uninstall(box.ctx(), purge=True, typed=lambda p: "delete") == 1
    assert (other/"precious.txt").exists() and any("does not look like a LucyTop data folder" in l for l in box.lines)


def test_purge_refuses_when_the_record_names_another_folder(box):
    install_for_purge(box)
    rec = json.loads(inst.record_path().read_text())
    rec["data_dir"] = "/some/other/folder"
    inst.record_path().write_text(json.dumps(rec))
    assert inst.uninstall(box.ctx(), purge=True, typed=lambda p: "delete") == 1
    assert data().exists() and any("another data folder" in l for l in box.lines)


def test_purge_reports_a_failed_delete(box, monkeypatch):
    install_for_purge(box)
    real = shutil_rmtree = inst.shutil.rmtree

    def failing(path, *a, **k):
        if Path(path) == data():
            raise PermissionError("locked")
        return real(path, *a, **k)
    monkeypatch.setattr(inst.shutil, "rmtree", failing)
    assert inst.uninstall(box.ctx(), purge=True, typed=lambda p: "delete") == 1
    assert not any("deleted the data folder" in l for l in box.lines)
    assert any(l.startswith("✗") and "locked" in l for l in box.lines)
    del shutil_rmtree


def test_upgrade_restarts_on_linux_with_systemctl_restart(box, monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    assert inst.install(box.ctx(yes=True, platform="linux")) == 0
    first = len(box.run.calls)
    assert inst.upgrade(box.ctx(yes=True, platform="linux")) == 0
    later = box.run.calls[first:]
    assert ["systemctl", "--user", "restart", f"{LABEL}.service"] in later


def test_upgrade_with_a_changed_plist_waits_for_bootout(box, monkeypatch):
    assert inst.install(box.ctx(yes=True)) == 0
    monkeypatch.setattr(inst, "stable_python", lambda: "/new/python3")
    first = len(box.run.calls)
    assert inst.upgrade(box.ctx(yes=True)) == 0
    later = [c[1] for c in box.run.calls[first:] if c[0] == "launchctl"]
    assert later.index("bootout") < later.index("print") < later.index("bootstrap")
    import plistlib
    assert plistlib.loads((box.home/"Library/LaunchAgents"/f"{LABEL}.plist").read_bytes())["ProgramArguments"][0] == "/new/python3"


def test_upgrade_prunes_old_sensor_builds(box):
    assert inst.install(box.ctx(yes=True)) == 0
    old = lucy_config.bin_dir()/"lucy-sensors-1"
    old.write_text("old")
    current = inst.sensor_target()
    assert current.exists()
    assert inst.upgrade(box.ctx(yes=True)) == 0
    assert not old.exists() and current.exists()


def test_stable_python_never_the_temporary_environment(monkeypatch, tmp_path):
    monkeypatch.setattr(lucy_python, "venv_dir", lambda path=None: str(tmp_path/"none"))
    monkeypatch.delenv("LUCY_PYTHON", raising=False)
    assert lucy_python.chosen() == sys.executable
    monkeypatch.setenv("LUCYTOP_BOOT_ENV", sys.prefix)   # running inside install.sh's throwaway environment
    monkeypatch.setattr(lucy_python, "find", lambda: "/stable/python3")
    assert lucy_python.temporary() and lucy_python.chosen() == "/stable/python3"


def test_service_and_access_name_the_stable_python(box, monkeypatch):
    got = {}
    monkeypatch.setattr(lucy_access, "status", lambda: {"cli": True, "server": False, "hook": False})
    monkeypatch.setattr(lucy_access, "on", lambda python=None: got.update(python=python) or "on done")
    monkeypatch.setenv("LUCYTOP_BOOT_ENV", sys.prefix)
    assert inst.install(box.ctx(answer=lambda q: "y" if "Claude Code" in q else "")) == 0
    import plistlib
    service = plistlib.loads((box.home/"Library/LaunchAgents"/f"{LABEL}.plist").read_bytes())["ProgramArguments"][0]
    assert got["python"] == service == str(venv_py())


def test_uninstall_warns_about_unrecorded_entries_using_the_venv(box, monkeypatch):
    assert inst.install(box.ctx()) == 0   # nobody to ask: no service, no access
    unit = box.home/"Library/LaunchAgents"/f"{LABEL}.plist"
    unit.parent.mkdir(parents=True)
    unit.write_text(f"<plist>{venv_py()}</plist>")   # e.g. installed later by LucyTop itself
    monkeypatch.setattr(lucy_access, "interpreters", lambda: {"server": str(venv_py()), "hook": None})
    off = []
    monkeypatch.setattr(lucy_access, "off", lambda: off.append(1) or "off")
    assert inst.uninstall(box.ctx()) == 0
    text = "\n".join(box.lines)
    assert f"warning: {unit} runs" in text and "Claude Code access (server) runs" in text
    assert unit.exists() and off == []


def test_setting_reads_yaml_when_available(tmp_path):
    cfg = tmp_path/"lucytop.yaml"
    cfg.write_text((REPO/"config/lucytop.yaml").read_text().replace('  data_dir: ""', "  data_dir: ~", 1))
    assert lucy_python.setting("paths.data_dir", str(cfg)) is None          # YAML null, not "~"
    assert lucy_python._text_setting("paths.data_dir", str(cfg)) == "~"   # what the text fallback alone would say
    assert lucy_python.data_dir("darwin", path=str(cfg)) == str(lucy_config.data_dir("darwin"))


def test_lucy_python_wins_over_the_venv(monkeypatch, tmp_path):
    venv = tmp_path/"venv"
    (venv/"bin").mkdir(parents=True)
    (venv/"bin/python3").write_text("")
    monkeypatch.setattr(lucy_python, "venv_dir", lambda path=None: str(venv))
    monkeypatch.setattr(lucy_python, "probe", lambda path: (3, 12, True))
    monkeypatch.setenv("LUCY_PYTHON", sys.executable)
    monkeypatch.delenv(lucy_python.GUARD, raising=False)
    monkeypatch.setattr(lucy_python.os, "execv", lambda *a: (_ for _ in ()).throw(Exec(a)))
    lucy_python.ensure("/x/lucytop.py")   # usable and LUCY_PYTHON set: no re-exec into the venv


def test_probe_does_not_follow_redirects(server):
    class Redirect(Handler):
        def do_GET(self):
            Handler.seen.append({"path": self.path})
            if self.path == "/redir":
                self.send_response(302)
                self.send_header("Location", f"{server}/v1/models")
                self.end_headers()
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Redirect)
    threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": .02}, daemon=True).start()
    try:
        Handler.seen = []
        assert inst.probe(f"http://127.0.0.1:{srv.server_address[1]}/redir", "data", 1) is None
        assert [s["path"] for s in Handler.seen] == ["/redir"]
    finally:
        srv.shutdown()
        srv.server_close()


@pytest.mark.slow
def test_install_sh_offers_brew_python(shbox):
    prefix = shbox.tmp/"brew-prefix"
    prefix.mkdir()
    script(shbox.bin, "brew", f'echo "$*" >> "{shbox.tmp}/BREW"\n'
                              f'case "$1" in --prefix) echo "{prefix}";; install) cp "{shbox.bin}/python3" "{shbox.bin}/python3.12"; '
                              f'sed -i.bak "s/exit 1 ;;/exit 0 ;;/" "{shbox.bin}/python3.12";; esac\n')
    got = shbox.run("--yes")
    assert got.returncode == 0, got.stdout+got.stderr
    assert "install python@3.12" in (shbox.tmp/"BREW").read_text()
    assert f"python3.12 {REPO}/lucytop.py --install --yes" in (shbox.home/"HANDOVER").read_text()


@pytest.mark.slow
def test_install_sh_brew_prefix_not_writable_is_not_offered(shbox):
    prefix = shbox.tmp/"brew-prefix"
    prefix.mkdir()
    prefix.chmod(0o555)
    script(shbox.bin, "brew", f'echo "$*" >> "{shbox.tmp}/BREW"\ncase "$1" in --prefix) echo "{prefix}";; esac\n')
    shbox.env["LUCYTOP_MICROMAMBA_SHA256"] = ""   # no pin: this test is about brew only
    try:
        got = shbox.run("--yes")
    finally:
        prefix.chmod(0o755)
    assert got.returncode == 2 and "install" not in (shbox.tmp/"BREW").read_text()
    assert not (shbox.tmp/"REAL-CURL-BLOCKED").exists()


@pytest.mark.slow
def test_install_sh_refuses_without_a_pinned_checksum(shbox):
    fake_toolchain(shbox)
    shbox.env["LUCYTOP_MICROMAMBA_SHA256"] = ""   # set but empty: no pin
    got = shbox.run("--yes")
    assert got.returncode == 2 and "no sha256 pinned" in got.stdout+got.stderr
    assert not (shbox.tmp/"CURL-URLS").exists()


@pytest.mark.slow
def test_install_sh_refuses_a_plain_http_url(shbox):
    fake_toolchain(shbox)
    shbox.env["LUCYTOP_MICROMAMBA_URL"] = "http://example.invalid/micromamba"
    got = shbox.run("--yes")
    assert got.returncode == 2 and "must be https" in got.stdout+got.stderr and not (shbox.tmp/"CURL-URLS").exists()


@pytest.mark.slow
@pytest.mark.serial
def test_install_sh_bounds_micromamba(shbox):
    fake_toolchain(shbox)
    mamba = shbox.tmp/"micromamba-src"
    mamba.write_text(SH+"sleep 30\n")
    shbox.env["LUCYTOP_MICROMAMBA_SHA256"] = hashlib.sha256(mamba.read_bytes()).hexdigest()
    shbox.env["LUCYTOP_TOOL_TIMEOUT"] = "2"
    start = time.monotonic()
    got = shbox.run("--yes")
    assert got.returncode == 2 and time.monotonic()-start < 15
    assert "stopped" in got.stdout+got.stderr
    assert not (shbox.home/"Library/Application Support/LucyTop/Lazy/tools/env").exists()


# Review round 2 ----------------------------------------------------------------------------------------------------

PINS = {"osx-arm64": "c547639f5caf742236641c362746abb4a3505774753ecd08fe341643670c4c01",
        "osx-64": "8421462a1ef1df9f7acd114f9e2a24c1332ce4f4e29f44465b4acb44e2755172",
        "linux-64": "701f39c06f8e6a670a0e186c8479b9e5c0502a2f0cda6cef65d83bdd2875e8bd",
        "linux-aarch64": "3bb56786e21b9b24024f599fe9185b4a59dc3f9f59937a42311ee583adbbb23c"}


def test_micromamba_is_pinned_with_checksums():
    lucy_config.reset()
    chain = lucy_config.base(lucy_config.MAIN)["install"]["toolchain"]
    assert chain["version"] == "2.10.0-0" and chain["sha256"] == PINS
    assert set(chain["platforms"].values()) == set(PINS)
    assert inst.toolchain_url("darwin", "arm64") == \
        "https://github.com/mamba-org/micromamba-releases/releases/download/2.10.0-0/micromamba-osx-arm64"


def test_empty_pin_refused_before_asking(box, monkeypatch):
    pin(monkeypatch, "")
    (box.bin/"tmux").unlink()
    asked = []
    assert inst.install(box.ctx(answer=lambda q: asked.append(q) or "")) == 2
    assert not [q for q in asked if "micromamba" in q] and any("no sha256 pinned" in l for l in box.lines)


def old_service(box, python):
    """A collector service the owner had before install (loaded), running python."""
    plist = box.home/"Library/LaunchAgents"/f"{LABEL}.plist"
    plist.parent.mkdir(parents=True)
    argv = [str(python), "/owner/checkout/lucytop.py", "--collector", "run", "--scope", "service"]
    plist.write_bytes(lucy_service.launch_agent(LABEL, argv, box.home/"old.log"))
    box.run.loaded.add(LABEL)
    return plist, argv


def program(plist):
    import plistlib
    return plistlib.loads(plist.read_bytes())["ProgramArguments"]


def test_pre_existing_service_is_recorded_repointed_and_restored(box, tmp_path):
    old = tmp_path/"old-python3"
    old.write_text("")
    plist, argv = old_service(box, old)
    assert inst.install(box.ctx(yes=True)) == 0, box.lines
    rec = json.loads(inst.record_path().read_text())
    assert "service" not in rec and rec["service_previous"] == {"label": LABEL, "file": str(plist), "argv": argv}
    assert program(plist)[0] == str(venv_py())
    assert inst.install(box.ctx(yes=True)) == 0   # second run: kept, nothing rewritten, first record kept
    assert json.loads(inst.record_path().read_text())["service_previous"]["argv"] == argv
    first = len(box.run.calls)
    assert inst.uninstall(box.ctx()) == 0, box.lines
    assert plist.exists() and program(plist) == argv and LABEL in box.run.loaded
    assert box.run.ran("launchctl", "bootstrap")[-1] in box.run.calls[first:]
    assert not lucy_service.disabled()   # the owner's service keeps running


def test_pre_existing_service_with_a_gone_interpreter_gets_the_system_python(box, tmp_path):
    plist, argv = old_service(box, tmp_path/"deleted-python3")
    assert inst.install(box.ctx(yes=True)) == 0
    assert inst.uninstall(box.ctx()) == 0
    got = program(plist)
    assert got[1:] == argv[1:] and got[0] != str(venv_py()) and os.path.exists(got[0])
    assert not got[0].startswith(str(lucy_config.venv_dir()))


def test_backup_never_overwrites_an_earlier_one(box):
    bin_dir = box.home/".local/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir/"lucytop").write_text("mine\n")
    (bin_dir/"lucytop.before-lucytop").write_text("older backup\n")
    yes = box.ctx(answer=lambda q: "y" if "Replace" in q else "")
    assert inst.install(yes) == 0
    assert (bin_dir/"lucytop.before-lucytop").read_text() == "older backup\n"
    assert (bin_dir/"lucytop.before-lucytop.1").read_text() == "mine\n"
    assert inst.uninstall(box.ctx()) == 0
    assert (bin_dir/"lucytop").read_text() == "mine\n" and (bin_dir/"lucytop.before-lucytop").read_text() == "older backup\n"


def test_first_previous_link_target_is_kept(box):
    bin_dir = box.home/".local/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir/"lazy").symlink_to(OTHER)
    yes = lambda: box.ctx(answer=lambda q: "y" if "Replace" in q else "")
    assert inst.install(yes()) == 0
    (bin_dir/"lazy").unlink()
    (bin_dir/"lazy").symlink_to("/second/elsewhere/lazy")
    assert inst.install(yes()) == 0
    assert json.loads(inst.record_path().read_text())["links"][str(bin_dir/"lazy")] == {"previous": OTHER}
    assert inst.uninstall(box.ctx()) == 0
    assert os.readlink(bin_dir/"lazy") == OTHER


@pytest.mark.slow
def test_install_sh_reads_the_pinned_checksum_from_config(shbox):
    fake_toolchain(shbox)
    shbox.env.pop("LUCYTOP_MICROMAMBA_SHA256")   # install.sh must read config/lucytop.yaml's pin itself
    for uname_m, name in (("arm64", "osx-arm64"), ("x86_64", "osx-64")):
        shbox.env.update(LUCYTOP_UNAME_S="Darwin", LUCYTOP_UNAME_M=uname_m)
        got = shbox.run("--yes")
        out = got.stdout+got.stderr
        assert got.returncode != 0 and f"expected {PINS[name]}" in out, out   # the fake download does not match the pin


# Review round 3: the default label is never changed from a HOME that is not the login one -------------------------

def test_default_label_from_a_scratch_home_never_reaches_launchctl(box, monkeypatch):
    monkeypatch.delenv("LUCYTOP_COLLECTOR_LABEL")   # e.g. a handed-over installer that lost the test label
    asked = []
    inst.install(box.ctx(yes=True, answer=lambda q: asked.append(q) or "y"))
    changes = [c for c in box.run.calls if c[:1] == ["launchctl"] and c[1:2] != ["print"]]
    assert changes == [] and not [q for q in asked if "collector" in q]
    assert any("refusing to change the default collector service" in l for l in box.lines)
    assert not (box.home/"Library/LaunchAgents").exists()
    rec = json.loads(inst.record_path().read_text())
    rec["service"] = {"label": lucy_config.get("collector.label"), "file": "x"}
    lucy_config.write_private(inst.record_path(), json.dumps(rec))
    assert inst.uninstall(box.ctx()) == 1
    assert [c for c in box.run.calls if c[:1] == ["launchctl"] and c[1:2] != ["print"]] == []


def test_an_upgrade_starts_with_a_checked_backup(box, monkeypatch):
    """Nothing is changed before a snapshot was made and restored once; without one, nothing is upgraded."""
    import lucytop.plane.store as lucy_store
    import lucytop.storage.backup as lucy_backup
    lucy_store.open_db().close()
    ctx = box.ctx(yes=True)
    real = lucy_config.get
    monkeypatch.setattr(lucy_config, "get", lambda key, *a: 0 if key == "backup.min_free_gb" else real(key, *a))
    assert inst.step_backup(ctx, {}) and len(lucy_backup.snapshots()) == 1
    monkeypatch.setattr(lucy_backup, "drill", lambda now=None: {"ok": False, "why": "damaged"})
    assert not inst.step_backup(ctx, {}) and "can't be restored" in box.lines[-2] + box.lines[-1]
    monkeypatch.setattr(lucy_config, "get", lambda key, *a: 10**9 if key == "backup.min_free_gb" else real(key, *a))
    assert not inst.step_backup(ctx, {})
