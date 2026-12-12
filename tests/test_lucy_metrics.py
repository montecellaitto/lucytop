import subprocess
import time
from unittest.mock import patch

import lucy_metrics as m


def fake_config(tools=None):
    return {"toolchains": {"timeout": 3}, "projects": {"max": 5, "max_dirs": 10},
            "tools": tools or [{"name": "python3", "version_args": ["--version"]}, {"name": "ghost", "version_args": ["-v"]}]}


def test_toolchains_reports_found_tools_only():
    which = lambda n: "/usr/bin/python3" if n == "python3" else None
    with patch("lucy_metrics._tool_data", return_value=fake_config()), patch("shutil.which", side_effect=which), \
            patch("lucy_metrics.command", return_value="Python 3.12.1") as cmd:
        rows = m.toolchains()
    assert rows[0] == ("python3", "Python 3.12.1 · /usr/bin/python3")
    assert [r[0] for r in rows] == ["python3", "PATH"]
    assert "directories" in rows[1][1] and "executables" in rows[1][1]
    assert cmd.call_args.kwargs["timeout"] == 3


def test_toolchains_bounded():
    def hang(*a, **k):
        raise subprocess.TimeoutExpired(a, 1)
    with patch("lucy_metrics._tool_data", return_value=fake_config()), patch("shutil.which", return_value="/x/python3"), \
            patch("lucy_metrics.command", side_effect=hang):
        assert m.toolchains()[0] == ("python3", "(no version) · /x/python3")


def test_projects_dedupes_worktrees(tmp_path):
    home = str(tmp_path)
    now = int(time.time())

    def fake(*a, timeout=5):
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
    with patch("lucy_metrics._tool_data", return_value=fake_config()), patch("lucy_metrics.optional", side_effect=fake), \
            patch("os.path.expanduser", return_value=home):
        assert m.projects() == [("~/repo", "main · 2 changed · last commit 2h ago")]


def test_jobs_registered_as_state_jobs():
    import lucy_config
    assert m.JOBS[m.toolchains] == 3600 and m.JOBS[m.projects] == 300
    metric = lucy_config.get("collector.metric") or []
    assert "toolchains" not in metric and "projects" not in metric
    assert not any(j in p["jobs"] for p in lucy_config.get("ui.panels").values() for j in ("toolchains", "projects"))
