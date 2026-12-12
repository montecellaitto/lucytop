import os
import shutil
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
import conftest

NEVER = "io.lucytop.never-exists-guardtest"  # nonexistent label and bogus plist: harmless even if a guard fails
PLIST = "/nonexistent/never-exists-guardtest.plist"


def test_popen_launchctl_bootstrap_refused():
    with pytest.raises(Exception, match="login service"):
        subprocess.Popen(["launchctl", "bootstrap", "gui/1", PLIST])


def test_import_bound_run_through_sh_refused():
    from subprocess import run
    with pytest.raises(Exception, match="login service"):
        run(["sh", "-c", f"launchctl bootout gui/1/{NEVER}"])


def test_shell_string_and_systemctl_refused():
    with pytest.raises(Exception, match="login service"):
        subprocess.call(f"launchctl unload {PLIST}", shell=True)
    with pytest.raises(Exception, match="login service"):
        subprocess.check_call(["systemctl", "--user", "daemon-reload"])


def test_launchctl_print_is_allowed():
    shim = shutil.which("launchctl")
    if shim is None:
        pytest.skip("no launchctl")
    assert str(conftest.SHIMS) in shim  # children and os.system reach the shim first
    subprocess.run(["launchctl", "print", f"gui/1/{NEVER}"], capture_output=True, timeout=10)  # must not raise


def test_tmux_live_socket_refused():
    for argv in (["tmux", "-L", "lucytop-main", "-V"], ["tmux", "-Llucytop-main", "-V"],
                 ["tmux", "-S", "/private/tmp/tmux-501/lucytop-main", "-V"]):
        with pytest.raises(Exception, match="lucytop-main"):
            subprocess.Popen(argv)


def test_scratch_socket_is_set_and_allowed():
    assert os.environ["LUCYTOP_SOCKET"].startswith("lucytest-pytest-")
    if shutil.which("tmux"):
        subprocess.run(["tmux", "-L", os.environ["LUCYTOP_SOCKET"], "-V"], capture_output=True, timeout=10)


def test_shim_refuses_mutations_in_children(monkeypatch):
    monkeypatch.setattr(conftest, "ACTIVE", False)  # the in-process guard off, so the shim itself is what answers
    for tool, sub in (("launchctl", "bootout"), ("systemctl", "restart")):
        child = subprocess.Popen([str(conftest.SHIMS/tool), sub, NEVER], stderr=subprocess.PIPE, text=True)  # not run(): the per-test fixture
        err = child.communicate(timeout=10)[1]
        assert child.returncode == 1 and "refus" in err
    assert os.system(f"launchctl bootout gui/1/{NEVER} 2>/dev/null") != 0
