"""The guard: the never-read list, the fixed indexer tools and masking (plan 29 Task 3). Every file lives under the
test's scratch HOME (tmp_path); absolute never-read places are checked lexically only (no syscall on them)."""
import os
import socket
import stat
import time
from pathlib import Path

import pytest

import lucytop.core.config as lucy_config
import lucytop.knowledge.guard as lucy_guard


def home():
    return Path(os.environ["HOME"])


def make(path, data="hello\n"):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data)
    return path


def concrete(pattern):
    """A path a glob pattern matches: * -> x (a leading * keeps the suffix, so *.pem -> x.pem)."""
    return pattern.replace("*", "x")


def setting(monkeypatch, **values):
    real = lucy_config.get
    monkeypatch.setattr(lucy_config, "get", lambda key, *a: values[key] if key in values else real(key, *a))


# allowed() ---------------------------------------------------------------------------------------------------------

def test_guard_refuses_each_never_pattern(tmp_path):
    ok = make(home()/"notes/plan.md")
    assert lucy_guard.allowed(ok) == (True, "ok")
    for pattern in lucy_guard.NEVER:
        if pattern.startswith("~/"):   # a HOME-relative place: itself and everything under it
            target = home()/concrete(pattern[2:])
            inside = make(target/"inner.txt")
            for path, purpose in ((target, "list"), (inside, "read")):
                got = lucy_guard.allowed(path, purpose)
                assert got[0] is False and got[1].startswith("never"), (pattern, path, got)
                assert lucy_guard.never(path), (pattern, path)
        elif pattern.startswith("/"):   # outside the scratch HOME: lexical check only, nothing is touched
            assert lucy_guard.never(Path(concrete(pattern))/"inner"), pattern
        else:                           # a name pattern: any path component
            for path in (make(home()/"proj"/concrete(pattern)), make(home()/"proj2"/concrete(pattern)/"inner.txt")):
                got = lucy_guard.allowed(path)
                assert got[0] is False and got[1].startswith("never"), (pattern, path, got)
    # the path parts of SENSITIVE (lazy/catalog.py) count for any component, any case
    for name in ("Keychain-backup.txt", "aws-credentials.json", "proj/.ssh/known_hosts", "app/.env"):
        got = lucy_guard.allowed(make(home()/"misc"/name))
        assert got[0] is False and got[1].startswith("never"), (name, got)
    # the plan's must-haves are on the list
    for must in ("~/.ssh", "~/.gnupg", "~/.aws", "~/.kube", "~/.netrc", "~/.claude", "~/Library/Keychains",
                 ".git-credentials", ".npmrc", ".pgpass", "id_*", "*.keystore", "*.pem", "*.key", "*.p12", "*.kdbx",
                 ".env*", "~/Library/Mail", "~/Library/Messages", "~/Library/Containers", "~/Library/Group Containers",
                 "~/Library/Cookies", "~/.config/gcloud", "~/.docker/config.json"):
        assert must in lucy_guard.NEVER, must


def test_guard_refuses_secret_shaped_paths_and_never_stores_them_raw():
    bad = make(home()/"notes"/"password=hunter2.txt")
    got = lucy_guard.allowed(bad)
    assert got == (False, "secret in path")
    assert lucy_guard.path_text(bad) is None
    good = make(home()/"notes"/"plan.md")
    assert lucy_guard.path_text(good) == str(good)


def test_guard_resolves_symlinks():
    secret = make(home()/".ssh/id_ed25519", "-----BEGIN OPENSSH PRIVATE KEY-----\n")
    make(home()/".aws/credentials", "aws_secret_access_key=abc\n")
    (home()/"notes").mkdir()
    (home()/"notes/keys").symlink_to(home()/".ssh")                 # a folder the owner uses links into ~/.ssh
    (home()/"notes/cloud.txt").symlink_to(home()/".aws/credentials")
    (home()/"notes/loop").symlink_to(home()/"notes/loop")
    data = lucy_config.data_dir()
    make(data/"state.txt")
    (home()/"notes/state").symlink_to(data)
    assert lucy_guard.never(home()/"notes/keys/readme.txt") is None   # lexically fine: only the real path tells
    for path in (home()/"notes/keys/id_ed25519", home()/"notes/cloud.txt", home()/"notes/state/state.txt"):
        got = lucy_guard.allowed(path)
        assert got[0] is False and (got[1].startswith("never") or got[1] == "data folder"), (path, got)
    assert lucy_guard.allowed(home()/"notes/keys", "list")[0] is False
    assert lucy_guard.allowed(home()/"notes/loop")[0] is False
    assert secret.read_text()   # untouched


def test_guard_resolves_home_through_private_var(monkeypatch, tmp_path):
    """HOME given through a symlinked prefix (macOS /var -> /private/var) still matches the never-read list."""
    real = tmp_path/"realhome"
    make(real/".ssh/config")
    alias = tmp_path/"alias"
    alias.symlink_to(real)
    monkeypatch.setenv("HOME", str(alias))
    assert lucy_guard.allowed(real/".ssh/config")[1].startswith("never")
    assert lucy_guard.allowed(alias/".ssh/config")[1].startswith("never")
    assert lucy_guard.allowed(make(real/"notes/a.md"))[0] is True


def test_guard_refuses_data_folder_and_big_files(monkeypatch):
    data = lucy_config.data_dir()
    for path in (make(data/"state.sqlite3"), make(data/"knowledge/x.md"), make(data/"models/minilm/model.onnx")):
        assert lucy_guard.allowed(path) == (False, "data folder"), path
    cap = lucy_config.get("knowledge.max_file_kb")
    big = make(home()/"notes/big.txt", "x"*(cap*1024+1))
    assert lucy_guard.allowed(big) == (False, "too big")
    assert lucy_guard.allowed(big, "list") == (True, "ok")              # listing a big file is fine; reading is not
    assert lucy_guard.allowed(make(home()/"notes/fits.txt", "x"*(cap*1024)))[0] is True
    setting(monkeypatch, **{"knowledge.max_file_kb": 1})
    assert lucy_guard.allowed(make(home()/"notes/two.txt", "x"*2048)) == (False, "too big")


def test_guard_refuses_special_files_before_open(monkeypatch, tmp_path):
    notes = home()/"notes"
    notes.mkdir()
    os.mkfifo(notes/"pipe")
    assert lucy_guard.allowed(notes/"pipe") == (False, "not a regular file")   # returns at once: never opened
    sock_path = Path("/tmp")/f"lt-guard-{os.getpid()}.sock"   # AF_UNIX paths are short: the socket lives in /tmp
    sock = socket.socket(socket.AF_UNIX)
    try:
        sock.bind(str(sock_path))
        (notes/"sock").symlink_to(sock_path)
        assert lucy_guard.allowed(notes/"sock") == (False, "not a regular file")
    finally:
        sock.close()
        sock_path.unlink(missing_ok=True)
    (notes/"null").symlink_to("/dev/null")
    assert lucy_guard.allowed(notes/"null") == (False, "not a regular file")
    assert lucy_guard.allowed(notes, "read") == (False, "not a regular file")
    assert lucy_guard.allowed(notes, "list") == (True, "ok")
    assert lucy_guard.allowed(notes/"missing.txt") == (False, "missing")
    # an iCloud "dataless" placeholder would download on read: refused from its flags
    cloud = make(notes/"cloud.md")
    real_lstat, placeholder = os.lstat, os.path.realpath(cloud)

    def lstat(path, *a, **k):
        st = real_lstat(path, *a, **k)
        if os.fspath(path) == placeholder:
            return type("S", (), {"st_mode": st.st_mode, "st_size": st.st_size, "st_flags": lucy_guard.SF_DATALESS})()
        return st
    monkeypatch.setattr(lucy_guard.os, "lstat", lstat)
    assert lucy_guard.allowed(cloud) == (False, "dataless")


def test_guard_eperm_records_access_needed():
    folder = home()/"Documents"
    make(folder/"inner/a.md")
    meta = {}
    os.chmod(folder, 0)
    try:
        got = lucy_guard.allowed(folder/"inner/a.md", meta=meta)
    finally:
        os.chmod(folder, 0o755)
    assert got == (False, "access")
    assert meta == {"access.Documents": "needed"}
    assert lucy_guard.access_key(folder/"inner/a.md") == "access.Documents"


# run() --------------------------------------------------------------------------------------------------------------

def bin_with(tmp_path, monkeypatch, name, body):
    folder = tmp_path/"guardbin"
    folder.mkdir(exist_ok=True)
    script = folder/name
    script.write_text("#!/bin/sh\n"+body+"\n")
    script.chmod(0o755)
    monkeypatch.setenv("PATH", str(folder)+os.pathsep+os.environ["PATH"])
    return folder


def test_run_refuses_unknown_tool(tmp_path, monkeypatch):
    bin_with(tmp_path, monkeypatch, "man", 'echo "man $*"')
    for bad in (("curl", "http://x"), ("sh", "-c", "id"), ("bash",), ("claude", "-p")):
        with pytest.raises(lucy_guard.Refused):
            lucy_guard.run(*bad, timeout=1)
    with pytest.raises(lucy_guard.Refused):
        lucy_guard.run("man", "-P", timeout=1)                 # an option where a page name goes
    with pytest.raises(lucy_guard.Refused):
        lucy_guard.run("man", "ls; rm -rf /", timeout=1)
    with pytest.raises(lucy_guard.Refused):
        lucy_guard.run("man", "ls", "extra", timeout=1)        # fixed argument shapes
    key = make(home()/".ssh/id_rsa")
    with pytest.raises(lucy_guard.Refused):
        lucy_guard.run("mandoc", str(key), timeout=1)          # a path argument passes allowed()
    with pytest.raises(lucy_guard.Refused):
        lucy_guard.run("mdfind", str(home()), "anything at all", timeout=1)   # only the fixed query shapes
    with pytest.raises(lucy_guard.Refused):
        lucy_guard.run("git", str(home()), "yesterday; id", timeout=1)
    assert lucy_guard.run("man", "ls", timeout=5) == "man ls\n"
    assert set(lucy_guard.TOOLS) == {"man_w", "man", "mandoc", "mdfind", "mdls", "brew", "git"}


def test_tool_argv_shapes():
    page, file = "ls", "/tmp/x.1"
    assert lucy_guard.TOOLS["man_w"]() == ["man", "-w"]
    assert lucy_guard.TOOLS["man_w"](page) == ["man", "-w", page]
    assert lucy_guard.TOOLS["man"](page) == ["man", page]
    assert lucy_guard.TOOLS["mandoc"](file) == ["mandoc", "-T", "utf8", file]
    assert lucy_guard.TOOLS["brew"]() == ["brew", "info", "--json=v2", "--installed"]
    assert lucy_guard.TOOLS["git"]("/r", "2026-12-01") == ["git", "-C", "/r", "log", "--name-only", "--since=2026-12-01", "--format="]
    assert lucy_guard.TOOLS["mdls"](file)[:1] == ["mdls"] and lucy_guard.TOOLS["mdls"](file)[-1] == file
    assert lucy_guard.TOOLS["mdfind"]("/r", "used")[-2:] == ["-onlyin", "/r"]
    for bad in (("man", ("--help",)), ("mandoc", ("relative.1",)), ("git", ("/r", "--exec=id")), ("mdls", ("-x",))):
        with pytest.raises(lucy_guard.Refused):
            lucy_guard.TOOLS[bad[0]](*bad[1])


def test_run_bounded_timeout(tmp_path, monkeypatch):
    pids = tmp_path/"pids"
    # man (like the real one) starts a child that outlives it: here a sleeping grandchild that holds stdout open.
    bin_with(tmp_path, monkeypatch, "man", f'sleep 30 & echo $! > {pids}; echo partial; sleep 30')
    start = time.monotonic()
    with pytest.raises(TimeoutError):
        lucy_guard.run("man", "ls", timeout=0.5)
    assert time.monotonic()-start < 3
    grandchild = int(pids.read_text())
    deadline = time.monotonic()+3
    while time.monotonic() < deadline:
        try:
            os.kill(grandchild, 0)
        except ProcessLookupError:
            break
        time.sleep(0.05)
    else:
        pytest.fail("the tool's process group was not killed")
    # the leader exits but leaves a child holding stdout: the answer comes back without waiting for the child
    bin_with(tmp_path, monkeypatch, "man", f'(sleep 30 &) ; echo done')
    start = time.monotonic()
    assert lucy_guard.run("man", "ls", timeout=10) == "done\n"
    assert time.monotonic()-start < 3
    # an asked timeout is capped by knowledge.tool_timeout; zero or negative is refused
    setting(monkeypatch, **{"knowledge.tool_timeout": 1})
    bin_with(tmp_path, monkeypatch, "man", "sleep 30")
    start = time.monotonic()
    with pytest.raises(TimeoutError):
        lucy_guard.run("man", "ls", timeout=600)
    assert time.monotonic()-start < 4
    with pytest.raises(lucy_guard.Refused):
        lucy_guard.run("man", "ls", timeout=0)


def test_run_caps_output_and_closes_stdin(tmp_path, monkeypatch):
    setting(monkeypatch, **{"knowledge.tool_output_kb": 64})
    bin_with(tmp_path, monkeypatch, "man", "read line; echo \"stdin:[$line]\"; i=0; while [ $i -lt 4000 ]; do "
                                         "echo 'xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx'; "
                                         "i=$((i+1)); done; sleep 30")
    start = time.monotonic()
    out = lucy_guard.run("man", "ls", timeout=10)
    assert time.monotonic()-start < 5            # stops reading at the cap, kills the group, does not wait it out
    assert out.startswith("stdin:[]")
    assert len(out.encode()) <= 64*1024


# clean() ------------------------------------------------------------------------------------------------------------

def test_clean_masks_tokens():
    text = ("token=ghp_abcdefghijklmnopqrstuvwxyz0123\nAuthorization: Bearer abc.def.ghi\n"
            "url https://bob:hunter2@example.com/x\nplain line\n")
    got = lucy_guard.clean(text)
    assert "ghp_abcdefghijklmnopqrstuvwxyz0123" not in got and "hunter2" not in got and "abc.def.ghi" not in got
    assert "plain line" in got and got.count("\n") == text.count("\n")
    # man overstrike (bold N\bN, underline _\bx) goes before masking; bytes decode with replacement
    assert lucy_guard.clean("N\bNA\bAM\bME\bE _\bl_\bs") == "NAME ls"
    assert lucy_guard.clean(b"ok \xff password=hunter2") == "ok � password=[redacted]"


def test_guard_tunables_are_in_schema_and_readme():
    schema = lucy_config.schema()
    readme = (Path(lucy_config.__file__).resolve().parents[3]/"config/README.md").read_text()
    for key in ("max_file_kb", "tool_timeout", "tool_output_kb"):
        entry = schema[f"lucytop.yaml:knowledge.{key}"]
        assert lucy_config.validate_value(entry, lucy_config.get("knowledge."+key)) == lucy_config.get("knowledge."+key)
        assert f"`{key}`" in readme, key
