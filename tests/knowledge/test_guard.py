"""The guard: the never-read list, the fixed indexer tools and masking (plan 29 Task 3). Every file lives under the
test's scratch HOME (tmp_path); absolute never-read places are checked lexically only (no syscall on them)."""
import os
import shutil
import socket
import sys
import tempfile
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
    short = Path(tempfile.mkdtemp(prefix="lt-g", dir="/tmp"))   # AF_UNIX paths are short: a scratch folder in /tmp
    sock = socket.socket(socket.AF_UNIX)
    try:
        sock.bind(str(short/"s"))
        (notes/"sock").symlink_to(short/"s")
        assert lucy_guard.allowed(notes/"sock") == (False, "not a regular file")
    finally:
        sock.close()
        shutil.rmtree(short, ignore_errors=True)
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


# Canonical spelling, hard links, check-to-open --------------------------------------------------------------------

def case_insensitive():
    return sys.platform == "darwin" and os.path.exists(str(home()).upper())


@pytest.mark.skipif(sys.platform != "darwin", reason="APFS folds case and Unicode; other systems compare exactly")
def test_guard_canonical_spelling_cannot_bypass_never():
    if not case_insensitive():
        pytest.skip("the scratch volume is case-sensitive")
    make(home()/".kube/config", "token: x\n")
    make(home()/".aws/config", "[default]\n")
    make(home()/".ssh/id_rsa")
    make(home()/"Library/Application Support/Google/Chrome/Default/Login Data")
    upper = Path(str(home()).upper())
    (home()/"notes").mkdir()
    (home()/"notes/k").symlink_to(upper/".kube")                       # a link spelling HOME in upper case
    (home()/"notes/c").symlink_to(upper/"Library/Application Support/Google/Chrome")
    for path, purpose in ((upper/".kube/config", "read"), (home()/"notes/k/config", "read"), (home()/"notes/k", "list"),
                          (home()/"notes/c/Default/Login Data", "read"), (home()/".awſ/config", "read"),
                          (home()/".SSH/id_rsa", "read"), (home()/".KUBE/config", "read"), (home()/".Kube/config", "read")):
        got = lucy_guard.allowed(path, purpose)
        assert got[0] is False and got[1].startswith("never"), (path, got)
    data = lucy_config.data_dir()
    make(data/"state.sqlite3")
    assert lucy_guard.allowed(Path(str(data).upper())/"state.sqlite3") == (False, "data folder")
    assert lucy_guard.allowed(make(upper/"notes/plan.md"))[0] is True


def test_guard_refuses_hard_links():
    key = make(home()/".ssh/id_ed25519", "-----BEGIN OPENSSH PRIVATE KEY-----\nabc\n-----END OPENSSH PRIVATE KEY-----\n")
    (home()/"notes").mkdir()
    os.link(key, home()/"notes/innocent.txt")      # another name for a never-read file, in an indexed folder
    assert lucy_guard.allowed(home()/"notes/innocent.txt") == (False, "hard link")
    assert lucy_guard.allowed(home()/"notes/innocent.txt", "list") == (False, "hard link")
    with pytest.raises(lucy_guard.Refused):
        lucy_guard.read(home()/"notes/innocent.txt")


def test_read_is_checked_opened_and_capped(monkeypatch):
    ok = make(home()/"notes/plan.md", "plan\n")
    assert lucy_guard.read(ok) == b"plan\n"
    make(home()/".ssh/id_rsa")
    (home()/"notes/keys").symlink_to(home()/".ssh")
    for bad in (home()/"notes/keys/id_rsa", home()/".ssh/id_rsa", home()/"notes"):
        with pytest.raises(lucy_guard.Refused):
            lucy_guard.read(bad)
    os.mkfifo(home()/"notes/pipe")
    with pytest.raises(lucy_guard.Refused):
        lucy_guard.read(home()/"notes/pipe")
    setting(monkeypatch, **{"knowledge.max_file_kb": 1})
    with pytest.raises(lucy_guard.Refused):
        lucy_guard.read(make(home()/"notes/big.txt", "x"*2048))


@pytest.mark.slow
@pytest.mark.serial
def test_read_refuses_a_fifo_without_blocking():
    (home()/"notes").mkdir(parents=True, exist_ok=True)
    os.mkfifo(home()/"notes/pipe")
    start = time.monotonic()
    with pytest.raises(lucy_guard.Refused):
        lucy_guard.read(home()/"notes/pipe")
    assert time.monotonic()-start < 1


def swap_at_open(monkeypatch, target, swap):
    """Run swap() just before the guard opens target: the race between the check and the open."""
    real_open, target = os.open, os.path.realpath(target)

    def racing(path, flags, *a, **k):
        if os.fspath(path) == target:
            swap()
        return real_open(path, flags, *a, **k)
    monkeypatch.setattr(lucy_guard.os, "open", racing)


def test_symlink_swapped_between_check_and_open_is_refused(monkeypatch):
    secret = make(home()/".ssh/id_rsa", "-----BEGIN RSA PRIVATE KEY-----\n")
    doc = make(home()/"notes/doc.txt", "fine\n")

    def to_link():
        doc.unlink()
        doc.symlink_to(secret)
    swap_at_open(monkeypatch, doc, to_link)
    with pytest.raises(lucy_guard.Refused, match="changed"):
        lucy_guard.read(doc)
    monkeypatch.undo()
    other = make(home()/"notes/other.txt", "other\n")
    doc.unlink()
    make(doc, "fine\n")

    def to_other_file():
        os.replace(other, doc)                       # a different file under the checked name
    swap_at_open(monkeypatch, doc, to_other_file)
    assert lucy_guard.allowed(doc) == (False, "changed")


@pytest.mark.slow
@pytest.mark.serial
def test_fifo_swapped_in_before_open_does_not_block(monkeypatch):
    doc = make(home()/"notes/doc.txt", "fine\n")

    def to_fifo():
        doc.unlink()
        os.mkfifo(doc)
    swap_at_open(monkeypatch, doc, to_fifo)
    start = time.monotonic()
    with pytest.raises(lucy_guard.Refused):
        lucy_guard.read(doc)
    assert time.monotonic()-start < 1


def test_run_hands_the_tool_the_checked_path(tmp_path, monkeypatch):
    bin_with(tmp_path, monkeypatch, "mandoc", 'echo "$*"; cat "$3"')
    real = make(home()/"man/ls.1", ".TH LS 1\n")
    (home()/"notes").mkdir()
    (home()/"notes/ls.1").symlink_to(real)
    got = lucy_guard.run("mandoc", str(home()/"notes/ls.1"), timeout=5).split("\n")
    # mandoc is handed the checked file itself (/dev/fd/N, never a path reopened by name: preflight F8)
    assert got[0].split()[:2] == ["-T", "utf8"] and got[0].split()[2].startswith("/dev/fd/") and got[1] == ".TH LS 1"
    bin_with(tmp_path, monkeypatch, "mdls", 'env')
    monkeypatch.setenv("GIT_DIR", "/elsewhere")
    env = lucy_guard.run("mdls", str(real), timeout=5)
    assert "GIT_DIR" not in env and "MANPAGER=cat" in env



def test_run_mandoc_descriptor_survives_a_swap_and_unzips(tmp_path, monkeypatch):
    """The file mandoc reads is the one checked: swapping the path afterwards cannot redirect it. A gzipped page is
    unpacked by the guard (capped by knowledge.max_file_kb) and handed over the same way; a bomb is refused."""
    import gzip
    bin_with(tmp_path, monkeypatch, "mandoc", 'sleep 0.3; cat "$3"')
    page = make(home()/"man/man1/ls.1", ".TH LS 1\nthe real page\n")
    key = make(home()/".ssh/id_rsa", "-----BEGIN OPENSSH PRIVATE KEY-----\n")
    vet, swapped = lucy_guard._vet, []

    def then_swap(path, *a, **k):   # the path is swapped for a symlink into ~/.ssh right after the check
        got = vet(path, *a, **k)
        page.unlink()
        page.symlink_to(key)
        swapped.append(path)
        return got
    monkeypatch.setattr(lucy_guard, "_vet", then_swap)
    assert lucy_guard.run("mandoc", str(page), timeout=5) == ".TH LS 1\nthe real page\n" and swapped
    monkeypatch.setattr(lucy_guard, "_vet", vet)
    packed = home()/"man/man1/cp.1.gz"
    packed.write_bytes(gzip.compress(b".TH CP 1\ncopy\n"))
    assert lucy_guard.run("mandoc", str(packed), timeout=5) == ".TH CP 1\ncopy\n"
    setting(monkeypatch, **{"knowledge.max_file_kb": 1})
    packed.write_bytes(gzip.compress(b"x"*4096))
    with pytest.raises(lucy_guard.Refused):
        lucy_guard.run("mandoc", str(packed), timeout=5)

HOME_ROOTS = [p for p in lucy_guard.NEVER if p.startswith("~/")]
NAME_PATTERNS = [p for p in lucy_guard.NEVER if not p.startswith(("~/", "/"))]


def spellings(text):
    """Case variants of a path text: all upper, swapped case, and alternate letters upper."""
    alt = "".join(ch.upper() if i % 2 else ch.lower() for i, ch in enumerate(text))
    return {text.upper(), text.swapcase(), alt} - {text}


@pytest.mark.parametrize("pattern", HOME_ROOTS)
def test_every_never_root_refused_in_any_case_through_a_symlink(pattern):
    """Each HOME never-read place, spelled with HOME and the place in other cases, reached through a symlink from an
    allowed folder: refused. On a case-sensitive volume such a spelling names nothing, so it is skipped there."""
    rel = concrete(pattern[2:])
    make(home()/rel/"inner.txt")
    (home()/"notes").mkdir()
    tried = 0
    for i, (h, r) in enumerate((h, r) for h in {str(home()), str(home()).upper()} for r in spellings(rel) | {rel}):
        variant = Path(h)/r
        if (h, r) == (str(home()), rel) or not os.path.exists(variant/"inner.txt"):
            continue   # the spelling as made, or one a case-sensitive volume cannot have
        link = home()/"notes"/f"link{i}"
        link.symlink_to(variant)
        for path, purpose in ((link/"inner.txt", "read"), (link, "list"), (variant/"inner.txt", "read")):
            got = lucy_guard.allowed(path, purpose)
            assert got[0] is False and got[1].startswith("never"), (pattern, path, got)
        tried += 1
    if not tried:
        pytest.skip("case-sensitive volume: no other spelling of this place exists")


@pytest.mark.parametrize("pattern", NAME_PATTERNS)
def test_every_never_name_refused_in_any_case(pattern):
    name = concrete(pattern)
    (home()/"notes").mkdir()
    real = make(home()/"proj"/name)
    tried = 0
    for i, variant in enumerate(sorted(spellings(name))):
        path = real.parent/variant
        if not os.path.exists(path):
            if sys.platform == "darwin":
                raise AssertionError(f"APFS should fold {variant}")
            continue
        link = home()/"notes"/f"l{i}"
        link.symlink_to(path)
        for target in (path, link):
            got = lucy_guard.allowed(target)
            assert got[0] is False and got[1].startswith("never"), (pattern, target, got)
        tried += 1
    if not tried:
        pytest.skip("case-sensitive volume: no other spelling of this name exists")


def test_absolute_never_places_refused_in_any_case_lexically():
    for pattern in (p for p in lucy_guard.NEVER if p.startswith("/")):
        for variant in spellings(concrete(pattern)):
            if sys.platform == "darwin":
                assert lucy_guard.never(Path(variant)/"inner"), variant


def test_guard_fails_closed(monkeypatch):
    doc = make(home()/"notes/doc.txt", "fine\n")
    assert lucy_guard.allowed(doc) == (True, "ok")
    with monkeypatch.context() as m:   # the kernel cannot name the open file: refused, never read
        m.setattr(lucy_guard, "_fd_path", lambda fd: None)
        assert lucy_guard.allowed(doc) == (False, "cannot canonicalise")
        with pytest.raises(lucy_guard.Refused):
            lucy_guard.read(doc)
    with monkeypatch.context() as m:   # realpath itself errors
        def boom(*a, **k):
            raise RuntimeError("realpath broke")
        m.setattr(lucy_guard.os.path, "realpath", boom)
        assert lucy_guard.allowed(doc) == (False, "cannot canonicalise")
    with monkeypatch.context() as m:   # the re-check after the open errors
        real_check, calls = lucy_guard._check, []

        def flaky(text, *a):
            calls.append(text)
            if len(calls) >= 3:
                raise RuntimeError("re-check broke")
            return real_check(text, *a)
        m.setattr(lucy_guard, "_check", flaky)
        assert lucy_guard.allowed(doc) == (False, "check failed")
        calls.clear()
        with pytest.raises(lucy_guard.Refused):
            lucy_guard.read(doc)
    with monkeypatch.context() as m:   # fstat of the open file errors
        def bad_fstat(fd):
            raise OSError(5, "I/O error")
        m.setattr(lucy_guard.os, "fstat", bad_fstat)
        assert lucy_guard.allowed(doc)[0] is False
    with monkeypatch.context() as m:   # HOME or the data folder cannot be resolved: nothing passes
        lucy_guard._ROOTS.clear()
        m.setattr(lucy_config, "data_dir", lambda *a: (_ for _ in ()).throw(RuntimeError("no data folder")))
        assert lucy_guard.allowed(doc) == (False, "check failed")
        assert lucy_guard.never(doc) == "check failed"
    lucy_guard._ROOTS.clear()
    assert lucy_guard.allowed(doc) == (True, "ok")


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
    assert lucy_guard.TOOLS["git"]("/r", "2026-12-01") == [
        "git", "-c", "core.fsmonitor=", "-c", "log.showSignature=false", "-C", "/r", "log", "--no-show-signature",
        "--no-ext-diff", "--no-textconv", "--name-only", "--since=2026-12-01", "--format="]
    assert lucy_guard.TOOLS["mdls"](file)[:1] == ["mdls"] and lucy_guard.TOOLS["mdls"](file)[-1] == file
    assert lucy_guard.TOOLS["mdfind"]("/r", "used")[-2:] == ["-onlyin", "/r"]
    for bad in (("man", ("--help",)), ("mandoc", ("relative.1",)), ("git", ("/r", "--exec=id")), ("mdls", ("-x",))):
        with pytest.raises(lucy_guard.Refused):
            lucy_guard.TOOLS[bad[0]](*bad[1])


@pytest.mark.slow
@pytest.mark.serial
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


def test_run_refuses_a_zero_timeout(tmp_path, monkeypatch):
    bin_with(tmp_path, monkeypatch, "man", 'echo "man $*"')
    for bad in (0, -1):
        with pytest.raises(lucy_guard.Refused):
            lucy_guard.run("man", "ls", timeout=bad)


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
    pem = "before\n-----BEGIN RSA PRIVATE KEY-----\nMIIEpAIBAAKCAQEA\nqwerty\n-----END RSA PRIVATE KEY-----\nafter"
    got = lucy_guard.clean(pem)
    assert "MIIEpAIBAAKCAQEA" not in got and "qwerty" not in got and got.startswith("before") and got.endswith("after")
    cut = lucy_guard.clean("x\n-----BEGIN OPENSSH PRIVATE KEY-----\nb3BlbnNzaC1rZXk\n")   # cut before its END line
    assert "b3BlbnNzaC1rZXk" not in cut and cut.startswith("x")


def test_guard_tunables_are_in_schema_and_readme():
    schema = lucy_config.schema()
    readme = (Path(lucy_config.__file__).resolve().parents[3]/"config/README.md").read_text()
    for key in ("max_file_kb", "tool_timeout", "tool_output_kb"):
        entry = schema[f"lucytop.yaml:knowledge.{key}"]
        assert lucy_config.validate_value(entry, lucy_config.get("knowledge."+key)) == lucy_config.get("knowledge."+key)
        assert f"`{key}`" in readme, key


def test_run_keeps_output_written_just_before_exit(tmp_path, monkeypatch):
    """The xdist flake of test_odd_brew_json_never_fatal: a select that times out just before the tool writes and exits
    must not drop what it wrote (the exit check drains the pipe before giving up on it)."""
    bin_with(tmp_path, monkeypatch, "man", 'echo "the page"')
    real, first, procs, popen = lucy_guard.select.select, [True], [], lucy_guard.subprocess.Popen

    def started(*a, **k):
        procs.append(popen(*a, **k))
        return procs[-1]

    def late(r, w, x, timeout):
        if first[0]:   # the tool writes and exits while this select is already timing out
            first[0] = False
            assert real(r, w, x, 5)[0]
            procs[0].wait(5)
            return [], [], []
        return real(r, w, x, timeout)
    monkeypatch.setattr(lucy_guard.subprocess, "Popen", started)
    monkeypatch.setattr(lucy_guard.select, "select", late)
    assert lucy_guard.run("man", "ls", timeout=5) == "the page\n"
