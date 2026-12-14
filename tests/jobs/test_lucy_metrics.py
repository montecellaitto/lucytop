import subprocess
import time
from unittest.mock import patch

import pytest

import lucytop.jobs.metrics as m


def fake_config(tools=None):
    return {"toolchains": {"timeout": 3}, "projects": {"max": 5, "max_dirs": 10},
            "tools": tools or [{"name": "python3", "version_args": ["--version"]}, {"name": "ghost", "version_args": ["-v"]}]}


def test_toolchains_reports_found_tools_only():
    which = lambda n: "/usr/bin/python3" if n == "python3" else None
    with patch("lucytop.jobs.metrics._tool_data", return_value=fake_config()), patch("shutil.which", side_effect=which), \
            patch("lucytop.jobs.metrics.command", return_value="Python 3.12.1") as cmd:
        rows = m.toolchains()
    assert rows[0] == ("python3", "Python 3.12.1 · /usr/bin/python3")
    assert [r[0] for r in rows] == ["python3", "PATH"]
    assert "directories" in rows[1][1] and "executables" in rows[1][1]
    assert cmd.call_args.kwargs["timeout"] == 3


def test_toolchains_bounded():
    def hang(*a, **k):
        raise subprocess.TimeoutExpired(a, 1)
    with patch("lucytop.jobs.metrics._tool_data", return_value=fake_config()), patch("shutil.which", return_value="/x/python3"), \
            patch("lucytop.jobs.metrics.command", side_effect=hang):
        assert m.toolchains()[0] == ("python3", "(no version) · /x/python3")


def test_projects_dedupes_worktrees(tmp_path):
    home = str(tmp_path)
    now = int(time.time())

    def fake(*a, timeout=5, **kw):
        if a[0] == "lsof":
            return f"p1\nn{home}/repo\nn{home}/repo/sub\nn/nowhere\nn/\n"
        top = {f"{home}/repo": f"{home}/repo", f"{home}/repo/sub": f"{home}/repo"}
        if "--show-toplevel" in a:
            return top.get(a[2], "")
        if "--abbrev-ref" in a:
            return "main"
        if "status" in a:
            return " M a\n?? b"
        return str(now - 7200)
    with patch("lucytop.jobs.metrics._tool_data", return_value=fake_config()), patch("lucytop.jobs.metrics.optional", side_effect=fake), \
            patch("os.path.expanduser", return_value=home):
        assert m.projects() == [("~/repo", "main · 2 changed · last commit 2h ago")]


def test_jobs_registered_as_state_jobs():
    import lucytop.core.config as lucy_config
    assert m.JOBS[m.toolchains] == 3600 and m.JOBS[m.projects] == 300
    metric = lucy_config.get("collector.metric") or []
    assert "toolchains" not in metric and "projects" not in metric
    assert not any(j in p["jobs"] for p in lucy_config.get("ui.panels").values() for j in ("toolchains", "projects"))


def test_toolchains_falls_back_to_stderr_and_drops_nvm():
    import lucytop.core.config as lucy_config
    names = [t["name"] for t in lucy_config.load("config/data/toolchains.yaml")["tools"]]
    assert "nvm" not in names
    err = subprocess.CompletedProcess(["java"], 0, stdout="", stderr='openjdk version "21"\nmore\n')
    with patch("subprocess.run", return_value=err):
        assert m.command("java", "-version", merge=True) == 'openjdk version "21"\nmore'
        assert m.command("java", "-version") == ""


@pytest.mark.slow
@pytest.mark.serial
def test_projects_scan_stops_at_budget(tmp_path):
    data = fake_config()
    data["projects"] = {"max": 5, "max_dirs": 50, "budget_seconds": 1, "lsof_timeout": 7}
    seen = []

    def slow(*a, timeout=5, **kw):
        seen.append((a[0], kw.get("env")))
        if a[0] == "lsof":
            return "\n".join(f"n/d{i}" for i in range(50))
        time.sleep(0.3)
        return ""
    start = time.monotonic()
    with patch("lucytop.jobs.metrics._tool_data", return_value=data), patch("lucytop.jobs.metrics.optional", side_effect=slow):
        rows = m.projects()
    assert time.monotonic() - start < 3
    assert rows[-1][0] == "…" and "scan stopped after 1s" in rows[-1][1] and "dirs not checked" in rows[-1][1]
    assert all(env == {"GIT_OPTIONAL_LOCKS": "0"} for cmd, env in seen if cmd == "git")


# Metal GPU (plan 34 Task 3): fake ioreg and sysctl on PATH, never the real IOKit
IOREG = ('+-o AGXAcceleratorG16X  <class AGXAcceleratorG16X, id 0x1000>\n'
         '    {\n'
         '      "PerformanceStatistics" = {"In use system memory"=6442450944,"Alloc system memory"=8589934592,'
         '"Device Utilization %"=37,"Renderer Utilization %"=30,"Tiler Utilization %"=12}\n'
         '    }\n')


def fake_gpu_tools(tmp_path, monkeypatch, ioreg=IOREG, wired="0"):
    import os
    import conftest
    bin_dir = tmp_path/"gpu-bin"
    conftest.fake_tool(bin_dir, "ioreg", 0, ioreg, err="")
    conftest.fake_tool(bin_dir, "sysctl", 0 if wired is not None else 1, wired or "", err="" if wired is not None else None)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")


def test_gpu_reads_memory_from_fake_ioreg(tmp_path, monkeypatch):
    fake_gpu_tools(tmp_path, monkeypatch)
    rows = dict(m.gpu())
    assert rows["GPU memory in use"] == "6.00 GiB" and rows["GPU memory allocated"] == "8.00 GiB"


def test_gpu_missing_keys_unavailable(tmp_path, monkeypatch):
    fake_gpu_tools(tmp_path, monkeypatch, ioreg='"PerformanceStatistics" = {"Device Utilization %"=5}\n', wired=None)
    rows = dict(m.gpu())
    assert rows["GPU"] == 5.0 and rows["Renderer"] == "Unavailable"
    assert rows["GPU memory in use"] == rows["GPU memory allocated"] == rows["Wired limit"] == "Unavailable"


def test_wired_limit_from_fake_sysctl(tmp_path, monkeypatch):
    import conftest
    fake_gpu_tools(tmp_path, monkeypatch, wired="0")
    assert dict(m.gpu())["Wired limit"] == "default"
    fake_gpu_tools(tmp_path, monkeypatch, wired="24576")
    assert dict(m.gpu())["Wired limit"] == "24576 MB"
    assert any("iogpu.wired_limit_mb" in c for c in conftest.fake_calls("sysctl"))


def test_gpu_rows_unchanged_for_overview(tmp_path, monkeypatch):
    fake_gpu_tools(tmp_path, monkeypatch)
    rows = m.gpu()
    assert rows[:3] == [("GPU", 37.0), ("Renderer", 30.0), ("Tiler", 12.0)]
    assert [r[0] for r in rows[3:]] == ["GPU memory in use", "GPU memory allocated", "Wired limit"]


@pytest.mark.slow   # starts a process group of real python processes
def test_swift_compile_runs_in_its_own_group_and_dies_with_the_collector(tmp_path):
    """e2e: swift-frontend outlived `--collector off`. compile_swift starts its own process group; kill_compiles()
    (the collector's stop) ends it and the children in it, bounded."""
    import os as _os
    import subprocess as _sp
    import sys as _sys
    import threading as _th
    import time as _time
    import lucytop.jobs.metrics as metrics
    pidfile = tmp_path/"child.pid"
    script = ("import subprocess,sys,time;c=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']);"
              f"open({str(pidfile)!r},'w').write(str(c.pid));time.sleep(60)")
    got = {}
    worker = _th.Thread(target=lambda: got.setdefault("error", _catch(metrics.compile_swift, _sys.executable, "-c", script, timeout=30)))
    worker.start()
    deadline = _time.monotonic()+10
    while not (pidfile.exists() and pidfile.read_text()) and _time.monotonic() < deadline:
        _time.sleep(0.05)
    child = int(pidfile.read_text())
    leader = next(iter(metrics._compiles))
    assert _os.getpgid(leader.pid) == leader.pid != _os.getpgid(0) and _os.getpgid(child) == leader.pid
    began = _time.monotonic()
    metrics.kill_compiles(wait=2)
    worker.join(5)
    assert not worker.is_alive() and _time.monotonic()-began < 5 and isinstance(got["error"], RuntimeError)
    assert not metrics._compiles
    for _ in range(50):
        try:
            _os.kill(child, 0)
        except ProcessLookupError:
            break
        _time.sleep(0.05)
    else:
        raise AssertionError("the compile's child outlived kill_compiles")


def _catch(fn, *a, **k):
    try:
        fn(*a, **k)
    except Exception as exc:
        return exc
    return None
