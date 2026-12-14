"""Guards for the project restructure (Task 14): written and passing on the flat layout, then run after the move.
They read whichever layout the checkout has (structure_helpers.MOVED) and compare it with the before-move records."""
import json
import os
import re
import shlex
import sys
from pathlib import Path
from unittest import mock

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import structure_helpers as h  # noqa: E402

FIXTURE = {name: json.loads((h.HERE/name).read_text(encoding="utf-8"))
           for name in ("surface.json", "security.json", "entry.json", "pane_commands.json")}
SHIMS = yaml.safe_load((h.HERE/"shims.yaml").read_text(encoding="utf-8")) if (h.HERE/"shims.yaml").exists() else {}
ROOT_MODULE = re.compile(r"^(lucy_\w+|lazy_\w+)\.(py|zsh)$|^\w+\.swift$")


# Module map --------------------------------------------------------------------------------------------------------

def test_every_repo_module_is_mapped():
    root = {p.name for p in h.REPO.iterdir() if p.is_file() and ROOT_MODULE.match(p.name)}
    if h.MOVED:
        assert root == set(SHIMS), "only the listed shims stay at the root"
        mapped = set(h.MAP.values())
        found = {str(p.relative_to(h.REPO)) for p in (h.REPO/"src").rglob("*")
                 if p.suffix in (".py", ".zsh", ".swift") and p.name != "__init__.py" and "__pycache__" not in p.parts}
        assert found <= mapped, f"unmapped modules in src/: {sorted(found-mapped)}"
    else:
        assert root <= set(h.MAP), f"unmapped modules: {sorted(root-set(h.MAP))}"
    assert all(h.path(old).is_file() for old in h.MAP), [old for old in h.MAP if not h.path(old).is_file()]


def test_import_lucytop_means_the_package(tmp_path):
    import lucytop
    if h.MOVED:
        assert Path(lucytop.__file__).resolve() == h.REPO/"src"/"lucytop"/"__init__.py"
        # From the checkout itself (cwd on sys.path, as `python3 -c` from the repo): still the package's modules.
        got = h.run([sys.executable, "-c", "import lucytop.cli,lucytop.plane.store as s;print(lucytop.cli.__file__,s.__file__)"],
                    tmp_path, timeout=60)
        assert got.returncode == 0, got.stderr
        assert all(Path(p).resolve().is_relative_to(h.REPO/"src"/"lucytop") for p in got.stdout.split())
    else:
        assert Path(lucytop.__file__).resolve() == h.REPO/"lucytop.py"


def test_no_code_imports_an_old_name():
    if not h.MOVED:
        pytest.skip("the flat layout imports the old names")
    old = "|".join(re.escape(Path(m).stem) for m in h.PY if m != "lucytop.py")
    pattern = re.compile(rf"^\s*(import|from)\s+({old})\b|^\s*import\s+lucytop\s*$|^\s*import\s+[\w.]+\s*,\s*({old})\b", re.M)
    files = [*(h.REPO/"src").rglob("*.py"), *(h.REPO/"tests").rglob("*.py"), h.REPO/"lazy", h.REPO/"lucytop.py"]
    bad = [f"{f.relative_to(h.REPO)}: {m.group(0).strip()}" for f in files if "structure" not in f.parts
           for m in pattern.finditer(f.read_text(encoding="utf-8"))]
    assert not bad, bad


# Public surface ----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("old", h.PY)
def test_public_surface_kept(old):
    module = h.load(old)
    missing = [name for name in FIXTURE["surface.json"][old] if not hasattr(module, name)]
    assert not missing, f"{h.modname(old)} lost {missing}"


# Collected tests ---------------------------------------------------------------------------------------------------

def test_collected_tests_not_fewer():
    before = set((h.HERE/"collected.txt").read_text(encoding="utf-8").splitlines()) - {""}
    now = h.collected()
    assert before <= now, f"tests dropped: {sorted(before-now)[:20]}"


# Security lists ----------------------------------------------------------------------------------------------------

def test_security_lists_unchanged():
    assert json.loads(json.dumps(h.security(), ensure_ascii=False)) == FIXTURE["security.json"]


# Entry points ------------------------------------------------------------------------------------------------------

def test_lucytop_help_unchanged(tmp_path):
    got = h.run([sys.executable, str(h.REPO/"lucytop.py"), "--help"], tmp_path, columns=100)
    assert got.returncode == 0, got.stderr
    assert h.normalise(got.stdout) == h.normalise(FIXTURE["entry.json"]["help"])


@pytest.mark.parametrize("args", [["--snapshot", "info"], ["--summary", "validate"]])
def test_lucytop_entry_points_run(tmp_path, args):
    got = h.run([sys.executable, str(h.REPO/"lucytop.py"), *args], tmp_path, timeout=120)
    assert got.returncode == 0, got.stderr[-2000:]
    assert got.stdout.strip()


def test_lazy_doctor_runs(tmp_path):
    got = h.run([sys.executable, str(h.REPO/"lazy"), "doctor"], tmp_path)
    assert got.returncode in (0, 1), got.stderr  # 1: no claude on the scratch PATH
    assert "Python" in got.stdout and "Claude CLI" in got.stdout


def test_lazy_route_unchanged(tmp_path):
    got = h.run([sys.executable, str(h.REPO/"lazy"), "route", "ls"], tmp_path)
    assert got.returncode == 0, got.stderr
    assert got.stdout == FIXTURE["entry.json"]["route_ls"]


def test_native_mcp_profile_lists_only_its_tools(tmp_path):
    assert FIXTURE["entry.json"]["native_tools"] == ["brief", "changes", "summary"]
    assert h.mcp_tools(h.path("lucy_mcp.py"), "native", tmp_path) == FIXTURE["entry.json"]["native_tools"]


# Pane commands -----------------------------------------------------------------------------------------------------

def builders():
    """The pane start commands the current code builds."""
    cli, header, cfg = h.load("lucytop.py"), h.load("lazy_header.py"), h.load("lucy_config.py")
    with mock.patch.object(cfg, "claude_cli", return_value="/fake/claude"):
        argvs = {k: cli.pane_command(k) for k in ("Home", "T", "Rail", "Logs", "B", "C")}
        argvs.update({"ctl:"+k: cli.control_command(k) for k in ("settings", "services", "prompts", "meta", "claude")})
    argvs["header"] = [sys.executable, str(Path(header.__file__).resolve()), "/scratch/lazy", "%5"]
    return argvs


def filled(command):
    return command.replace("{PY}", sys.executable).replace("{REPO}", str(h.REPO))


def scripts(argv):
    return [w for w in argv if w.endswith(".py") or w == str(h.REPO/"lazy")]


def test_pane_commands_point_at_existing_files():
    shims = {str(h.REPO/name) for name in SHIMS}
    for name, argv in builders().items():
        assert scripts(argv), name
        for script in scripts(argv):
            assert Path(script).is_file(), (name, script)
            assert script not in shims, (name, script)
    cli, panes = h.load("lucytop.py"), h.load("lucy_panes.py")
    server = json.loads(panes.mcp_json("C"))["mcpServers"]["lucytop"]["args"][0]
    assert Path(server) == h.path("lucy_mcp.py")
    heal = shlex.split(shlex.split(shlex.split(cli.control_action())[-1])[-1])   # F8: if-shell ... 'run-shell -b "<argv>"'
    assert Path(heal[1]) == h.REPO/"lucytop.py" and heal[2:] == ["--control", "--select"], heal
    for old in ("lazy_terminal.py", "lazy_header.py", "lazy_machine.py"):   # self-spawned by their own __file__
        assert Path(h.load(old).__file__).resolve() == h.path(old)


def test_old_pane_commands_upgrade_to_the_new_ones():
    """upgrade_command's mapping (restore_main applies it to a dead header; F4/CC respawn with pane_command)."""
    now = builders()
    for name, old in FIXTURE["pane_commands.json"].items():
        old = filled(old)
        if h.MOVED:
            upgraded = h.load("lucytop.py").upgrade_command(old) or shlex.split(old)
            assert upgraded == now[name], name
            assert h.load("lucytop.py").upgrade_command(old.replace(str(h.REPO), "/other/checkout")) is None, name
        else:
            assert old == shlex.join(now[name]), f"the fixture is today's {name} command"


# Paths -------------------------------------------------------------------------------------------------------------

def test_config_prompt_and_data_files_load():
    cfg = h.load("lucy_config.py")
    assert Path(cfg.ROOT).resolve() == h.REPO
    cfg.load(cfg.MAIN)
    for file in sorted((h.REPO/"config").rglob("*.yaml")):
        yaml.safe_load(file.read_text(encoding="utf-8"))
    prompts = sorted(p.stem for p in (h.REPO/"config"/"prompts").glob("*.md"))
    assert prompts
    for name in prompts:
        assert cfg.prompt_layers(name)["base"].strip(), name
    assert (cfg.ROOT/cfg.get("claude.lucy.runbook")).is_file()


def test_swift_sources_found_and_built_in_the_data_folder(monkeypatch):
    cfg, conn, metrics = h.load("lucy_config.py"), h.load("lucy_connections.py"), h.load("lucy_metrics.py")
    for name in ("LucySensors.swift", "LucyApps.swift"):
        assert h.path(name).is_file()
    cache = cfg.data_dir()/"bin" if h.MOVED else h.REPO/"__pycache__"
    calls = []

    def fake(*argv, **_):
        calls.append(argv)
        raise OSError("no swiftc in the guard")
    monkeypatch.setattr(conn.shutil, "which", lambda name, *a, **k: "/usr/bin/swiftc" if name == "swiftc" else None)
    monkeypatch.setattr(conn, "read", fake)
    monkeypatch.setattr(metrics, "command", fake)
    monkeypatch.setattr(metrics, "optional", lambda *a, **k: "")
    real_exists = Path.exists
    monkeypatch.setattr(Path, "exists", lambda p: False if p.name.startswith("lucy-sensors-") else real_exists(p))  # force a build
    saved = [(fn, attr, fn.__dict__.pop(attr)) for fn, attr in ((conn.sensor_helper, "path"), (metrics.app_inventory, "binary"))
             if attr in fn.__dict__]
    try:
        assert conn.sensor_helper() is None
        metrics.app_inventory()
    finally:
        conn.sensor_helper.__dict__.pop("path", None)
        metrics.app_inventory.__dict__.pop("binary", None)
        for fn, attr, value in saved:
            setattr(fn, attr, value)
    sensors, apps = calls[0], calls[1]
    assert Path(sensors[sensors.index("-o")+1]).parent == cache
    assert Path(sensors[sensors.index("-o")-1]) == h.path("LucySensors.swift")
    assert Path(apps[apps.index("-module-cache-path")+1]).is_relative_to(cache)
    assert Path(apps[apps.index("-o")-1]) == h.path("LucyApps.swift")


def test_every_configured_job_resolves():
    cfg = h.load("lucy_config.py")
    names = set(cfg.get("intervals.jobs")) | {j for panel in cfg.get("ui.panels").values() for j in panel.get("jobs", ())}
    assert names
    for name in sorted(names):
        assert callable(cfg.resolve(name)), name


def test_service_and_claude_access_commands_point_at_existing_files():
    service, access = h.load("lucy_service.py"), h.load("lucy_access.py")
    argv = service.argv("service")
    assert Path(argv[1]) == h.REPO/"lucytop.py" and argv[2:] == ["--collector", "run", "--scope", "service"]
    hook = shlex.split(access.hook_command())
    assert Path(hook[1]) == h.REPO/"lucytop.py" and hook[2:] == ["--summary", "core", "--quiet"]
    server = access.server_argv()
    assert Path(server[1]) == h.path("lucy_mcp.py") and Path(server[1]).is_file() and server[2:] == ["--profile", "native"]


# Shims (old root paths, removed in Stage 3) ----------------------------------------------------------------------

def moved_only():
    if not h.MOVED:
        pytest.skip("shims arrive with the move")


def test_shims_listed_forward_to_their_new_files():
    moved_only()
    cli = h.load("lucytop.py")
    assert set(SHIMS) == set(cli.MOVED), "shims.yaml and lucytop.cli.MOVED name the same old paths"
    for old, info in SHIMS.items():
        assert info["remove"] == "Stage 3" and info["new"] == h.MAP[old] == cli.MOVED[old]
        text = (h.REPO/old).read_text(encoding="utf-8")
        assert os.access(h.REPO/old, os.X_OK) and len(text.splitlines()) <= 12, old
        assert '"'+'", "'.join(Path(info["new"]).parts[1:])+'"' in text, old   # forwards to its own new file


@pytest.mark.parametrize("old", sorted(SHIMS))
def test_shim_refuses_to_be_imported(old, tmp_path):
    moved_only()
    got = h.run([sys.executable, "-c", f"import {Path(old).stem}"], tmp_path, timeout=30)
    assert got.returncode != 0 and "moved to src/lucytop" in got.stderr


def test_shims_behave_like_the_new_files(tmp_path):
    moved_only()
    (tmp_path/"session").mkdir()
    for old, args, env in (("lucy_panes.py", [], {}), ("lazy_terminal.py", ["--status"], {"LUCY_SESSION": str(tmp_path/"session")})):
        with mock.patch.dict(os.environ, env):
            outs = [h.run([sys.executable, str(script), *args], tmp_path, timeout=30) for script in (h.REPO/old, h.path(old))]
        assert [(o.returncode, o.stdout, o.stderr) for o in outs[:1]] == [(o.returncode, o.stdout, o.stderr) for o in outs[1:]], old
    assert h.mcp_tools(h.REPO/"lucy_mcp.py", "native", tmp_path) == FIXTURE["entry.json"]["native_tools"]


def test_restore_main_respawns_an_old_header_at_its_new_path():
    moved_only()
    cli = h.load("lucytop.py")
    old, calls = filled(FIXTURE["pane_commands.json"]["header"]), []
    def call(*args):
        calls.append(args)
        if args[0] == "list-panes":
            return "%1 0 Dashboard     F2\n%5 0 Lazy Terminal     F5\n%6 1 Lazy   ·   F5"
        if args[:2] == ("show-options", "-qv"):
            return {"@lucy_Home": "%1", "@lucy_B": "%5", "@lucy_header": "%6"}.get(args[-1], "")
        if args[-1] == "#{pane_start_command}":
            return old
        return ""
    with mock.patch.object(cli, "main_call", call), mock.patch.object(cli, "start_control", lambda: None):
        cli.restore_main()
    respawn = [a for a in calls if a[:3] == ("respawn-pane", "-t", "%6")]
    assert respawn == [("respawn-pane", "-t", "%6", *builders()["header"])]


def test_app_inventory_makes_a_private_bin_folder(monkeypatch):
    moved_only()
    cfg, metrics = h.load("lucy_config.py"), h.load("lucy_metrics.py")
    assert not cfg.bin_dir().exists()   # a fresh scratch HOME per test

    def fake(*argv, **_):
        raise OSError("no swiftc in the guard")
    monkeypatch.setattr(metrics, "command", fake)
    monkeypatch.setattr(metrics, "optional", lambda *a, **k: "")
    saved = metrics.app_inventory.__dict__.pop("binary", None)
    try:
        metrics.app_inventory()
    finally:
        metrics.app_inventory.__dict__.pop("binary", None)
        if saved is not None:
            metrics.app_inventory.binary = saved
    assert cfg.bin_dir().is_dir() and cfg.bin_dir().stat().st_mode & 0o777 == 0o700
