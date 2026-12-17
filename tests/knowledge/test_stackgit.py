"""Plan 42 T2: Stacks versions in git. Fixed argv (no shell, hooks off, "--" before paths, pinned in security.json),
one author per writer, an exact revert that is a new commit, and folder adoption (marker, never a foreign repo or an
unmarked non-empty folder). Real git only on a scratch Stacks folder; never a global config."""
import json
import os
import subprocess
from pathlib import Path
from unittest import mock

import pytest

import lucytop.knowledge.stackgit as stackgit
import lucytop.knowledge.stacks as stacks

SECRET = "ghp_abcdefghijklmnopqrstuvwxyz0123456789"
PINNED = json.loads((Path(__file__).resolve().parents[1]/"structure"/"security.json").read_text(encoding="utf-8"))["stacks.git"]
VALUES = {"file": "/x/stacks.bundle", "paths": ["projects/a.md", "-x.md"], "who": "lucy", "message": "lucy: write projects/a", "src": "ideas/a.md",
          "dst": "archive/ideas/a.md", "n": "5", "rev": "0123abc", "path": "projects/a.md",
          "tree": "0123abc", "parents": ["-p", "0123abc"], "mode": "100644", "blob": "0123abc"}   # doc 51: erase's verbs


@pytest.fixture
def folder(tmp_path, settings):
    root = tmp_path/"stacks"
    settings(**{"stacks.folder": str(root)})
    return root


def _git(root, *args):
    env = {"PATH": os.environ["PATH"], "HOME": str(root.parent), "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null"}
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, env=env, check=True).stdout


@pytest.mark.parametrize("verb", sorted(stackgit.ARGV))
def test_git_argv_fixed_and_pinned(folder, monkeypatch, verb):
    assert PINNED == {"PREFIX": list(stackgit.PREFIX), "ARGV": {k: list(v) for k, v in stackgit.ARGV.items()},
                      "ENV": list(stackgit.ENV), "ERASE_ENV": list(stackgit.ERASE_ENV), "REV": stackgit.REV.pattern, "ODD": list(stackgit.ODD),
                      "UNSAFE_CONFIG": stackgit.UNSAFE_CONFIG.pattern}
    words = stackgit.argv(verb, **VALUES)
    assert isinstance(words, list) and words[:len(stackgit.PREFIX)] == list(stackgit.PREFIX)
    assert "core.hooksPath=/dev/null" in words and "core.fsmonitor=" in words and "commit.gpgsign=false" in words
    for p in ("projects/a.md", "-x.md", "ideas/a.md", "archive/ideas/a.md"):   # every path after "--"
        if p in words:
            assert "--" in words and words.index("--") < words.index(p)
    if verb == "cat-file":   # one object name, starting with a hex rev: never an option
        assert words[-1] == "0123abc:projects/a.md"
    if verb == "commit":
        assert "--no-verify" in words and "--author=lucy <lucy@lucytop.local>" in words and "user.name=lucy" in words
    seen = {}
    monkeypatch.setattr(stackgit.shutil, "which", lambda name: "/usr/bin/git")
    monkeypatch.setattr(stackgit.subprocess, "run", lambda argv, **kw: seen.update(argv=argv, **kw) or
                        subprocess.CompletedProcess(argv, 0, "", ""))
    stackgit._run(stacks.folder(), verb, **VALUES)
    assert seen["shell"] is False and seen["argv"][1:] == words[1:] and seen["timeout"] <= stacks.CAPS["git_timeout"]
    assert set(seen["env"]) == set(stackgit.ENV) and seen["env"]["GIT_CONFIG_GLOBAL"] == "/dev/null"
    assert seen["env"]["GIT_DIR"] == str(stacks.folder()/".git") and seen["env"]["HOME"] != os.environ["HOME"]
    assert seen["env"]["GIT_LITERAL_PATHSPECS"] == "1" and "core.attributesFile=/dev/null" in words
    for bad in (lambda: stackgit._rev("--output=/tmp/x"), lambda: stackgit._rel(stacks.folder(), "../x.md")):
        with pytest.raises(stacks.Refused):   # values are checked before any argv: a rev is hex, a path stays inside
            bad()


REFUSED = {
    "unknown_author": lambda root: stackgit.commit(root, ["projects/a.md"], author="claude", message="x"),
    "voice_in_instructions": lambda root: stackgit.commit(root, ["instructions/a.md"], author="lucy", message="x"),
    "revert_by_a_voice": lambda root: stackgit.revert(stacks.page_path("projects", "a"), "0123abc", by="lucy"),
    "path_into_git": lambda root: stackgit.commit(root, [".git/config"], author="owner", message="x"),
    "voice_without_git": lambda root: _without_git(root),
}


def _without_git(root):
    """git unusable (ruling 8): the owner writes on, unversioned; a voice is refused before anything is written."""
    with mock.patch.object(stackgit, "_git", return_value=None):
        stacks.write(stacks.page_path("projects", "own"), "x", {}, author="owner", why="x")
        assert (root/"projects"/"own.md").is_file() and not (root/".git").exists()
        try:
            stacks.write(stacks.page_path("projects", "a"), "x", {}, author="lucy", why="x")
        finally:
            assert not (root/"projects"/"a.md").exists()


def _pages(root):
    return {p: p.read_bytes() for p in root.rglob("*.md")}


def _glob_pathspec(root):
    """A wildcard is never a page name nor a path git sees; another page's pending edit is never committed."""
    for name in ("a", "b"):
        stacks.write(stacks.page_path("projects", name), name, {}, author="owner", why=name)
    b = root/"projects"/"b.md"
    b.write_bytes(b.read_bytes()+b"the owner's pending edit\n")
    head, before = _git(root, "rev-parse", "HEAD"), _pages(root)
    for act in (lambda: stacks.write(root/"projects"/"*.md", "x", {}, author="lucy", why="x"),
                lambda: stackgit.commit(root, ["projects/*.md"], author="lucy", message="x"),
                lambda: stackgit.commit(root, ["projects/[ab].md"], author="owner", message="x")):
        with pytest.raises(stacks.Refused):
            act()
    assert _git(root, "rev-parse", "HEAD") == head and _pages(root) == before
    stacks.write(stacks.page_path("projects", "a"), "a2", {}, author="lucy", why="a2")
    assert _git(root, "show", "--name-only", "--format=", "HEAD").split() == ["projects/a.md"]
    assert _git(root, "status", "--porcelain").splitlines() == [" M projects/b.md"]


def _commit_fails(root):
    """A failed commit puts the disk back (old bytes, old name; a new page set aside) and refuses; the next writer's
    commit names only its own page."""
    a = stacks.page_path("projects", "a")
    stacks.write(a, "one", {}, author="owner", why="one")
    head, before, real = _git(root, "rev-parse", "HEAD"), _pages(root), stackgit._run

    def failing(r, verb, **kw):
        if verb == "commit":
            raise stacks.Refused("git commit failed: test")
        return real(r, verb, **kw)
    with mock.patch.object(stackgit, "_run", failing):
        for act in (lambda: stacks.write(a, "two", {}, author="lucy", why="two"),
                    lambda: stacks.write(stacks.page_path("projects", "c"), "new", {}, author="luke", why="c"),
                    lambda: stacks.archive(a, author="lucy")):
            with pytest.raises(stacks.Refused):
                act()
    assert _pages(root) == before and _git(root, "rev-parse", "HEAD") == head
    assert list((Path(os.environ["HOME"]).rglob("unsaved/*projects-c.md")))   # the new page is kept, outside Stacks
    stacks.write(stacks.page_path("projects", "d"), "d", {}, author="owner", why="d")
    assert _git(root, "show", "--name-only", "--format=", "HEAD").split() == ["projects/d.md"]


def _timeout_lock(root):
    """A timed-out commit leaves no index.lock behind (the call made it), and the next write goes through."""
    a = stacks.page_path("projects", "a")
    stacks.write(a, "one", {}, author="owner", why="one")
    before, real = a.read_bytes(), subprocess.run

    def slow(argv, **kw):
        if "commit" in argv:
            (root/".git"/"index.lock").write_text("")
            raise subprocess.TimeoutExpired(argv, 1)
        return real(argv, **kw)
    with mock.patch.object(stackgit.subprocess, "run", slow), pytest.raises(stacks.Refused):
        stacks.write(a, "two", {}, author="lucy", why="two")
    assert not (root/".git"/"index.lock").exists() and a.read_bytes() == before
    stacks.write(a, "three", {}, author="lucy", why="three")
    assert _git(root, "log", "-1", "--format=%s") == "lucy: three\n"


def _log_fails(root):
    """The commit was made but its id could not be read: saved (never undone), the id unknown."""
    a, real = stacks.page_path("projects", "a"), stackgit._run
    stacks.write(a, "one", {}, author="owner", why="one")

    def failing(r, verb, **kw):
        if verb == "log":
            raise stacks.Refused("git log failed: test")
        return real(r, verb, **kw)
    with mock.patch.object(stackgit, "_run", failing):
        stacks.write(a, "two", {}, author="lucy", why="two")
        (root/"projects"/"b.md").write_text("b\n")
        assert stackgit.commit(root, ["projects/b.md"], author="owner", message="b") == stackgit.UNKNOWN
    assert stacks.read(a).body.strip() == "two" and _git(root, "log", "--format=%s").split("\n")[:2] == ["owner: b", "lucy: two"]


SCENARIOS = {"log_fails_after_commit": _log_fails, "glob_pathspec": _glob_pathspec, "commit_fails_restored": _commit_fails, "timeout_clears_lock": _timeout_lock}


@pytest.mark.real_tools("git")
@pytest.mark.parametrize("author", [*stacks.AUTHORS, *sorted(REFUSED), *sorted(SCENARIOS)])
def test_commit_author_per_writer(folder, author):
    if author in REFUSED:
        with pytest.raises(stacks.Refused):
            REFUSED[author](stacks.folder())
        return
    if author in SCENARIOS:
        return SCENARIOS[author](stacks.folder())
    page = stacks.page_path("projects", "a")
    stacks.write(page, "first", {}, author=author, why=f"write projects/a {SECRET}\nsecond line")
    first = page.read_bytes()
    stacks.write(page, "second", {}, author=author, why="edit")
    shown = _git(folder, "log", "--format=%an|%ae|%cn|%ce|%s").splitlines()
    assert shown[0] == f"{author}|{author}@lucytop.local|{author}|{author}@lucytop.local|{author}: edit"
    assert shown[1].startswith(f"{author}|") and SECRET not in "\n".join(shown) and "second line" not in shown[1]
    assert shown[-1] == "owner|owner@lucytop.local|owner|owner@lucytop.local|owner: start the Stacks repo"
    # a revert restores the exact prior bytes, as a new commit by the owner, and history keeps everything
    old = stackgit.log("projects/a.md")[1].sha
    sha = stackgit.revert(page, old, by="control")
    assert page.read_bytes() == first and sha and len(stackgit.log()) == len(shown)+1
    assert stackgit.log(n=1)[0] == stackgit.Entry(sha, "owner", stackgit.log(n=1)[0].at, f"owner: revert projects/a to {old[:12]}")
    assert stackgit.diff(old, "projects/a.md") == ""


def _foreign_repo(root):
    root.mkdir()
    _git(root, "init", "-q")
    return root


def _unmarked(root):
    (root/"notes").mkdir(parents=True)
    (root/"notes"/"mine.txt").write_text("the owner's own notes\n")
    return root


def _marked(root):
    _unmarked(root)
    (root/stacks.MARKER).write_text("")
    return root


def _target_exists(root):
    (root/"projects").mkdir(parents=True)
    (root/"projects"/"a.md").write_text("the owner's page, before LucyTop\n")
    return root


def _gitfile(root):
    _marked(root)
    (root/".git").write_text("gitdir: /nowhere/else\n")
    return root


def _raw_config(text):
    def make(root):
        _marked(root)
        _git(root, "init", "-q")
        with open(root/".git"/"config", "a", encoding="utf-8") as f:
            f.write(text)
        _git(root, "config", "--file", ".git/config", "--no-includes", "--list")   # git itself accepts the form
        return root
    return make


def _unsafe_config(key, value):
    def make(root):
        _marked(root)
        _git(root, "init", "-q")
        _git(root, "config", key, value)
        return root
    return make


ADOPTION = {"gitfile": (_gitfile, False), "marked_with_filter": (_unsafe_config("filter.x.clean", "cat"), False),
            "marked_with_hookspath": (_unsafe_config("core.hooksPath", "/nowhere"), False),
            "one_line_include": (_raw_config("[include] path = /nowhere/else\n"), False),
            "one_line_filter": (_raw_config('[filter "a"] clean = cat\n'), False),
            "empty": (lambda root: root, True), "marked": (_marked, True), "target_exists_unmarked": (_target_exists, False),
            "foreign_repo": (_foreign_repo, False), "non_empty_unmarked": (_unmarked, False)}


@pytest.mark.real_tools("git")
@pytest.mark.parametrize("case", sorted(ADOPTION))
def test_foreign_repo_never_adopted(folder, case):
    make, adopted = ADOPTION[case]
    make(folder)
    root = stacks.folder()
    if not adopted:
        before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
        with pytest.raises(stacks.Refused):
            stackgit.ensure()
        for act in (lambda: stacks.write(stacks.page_path("projects", "a"), "x", {}, author="owner", why="x"),
                    lambda: stacks.archive(stacks.page_path("projects", "a"), author="owner")):
            with pytest.raises(stacks.Refused):   # refused before the disk
                act()
        assert {p: p.read_bytes() for p in root.rglob("*") if p.is_file()} == before
        assert case != "foreign_repo" or _git(root, "status", "--porcelain", "--untracked-files=no") == ""
        return
    stackgit.ensure()
    stackgit.ensure()   # idempotent
    assert (root/stacks.MARKER).is_file()
    tracked = set(_git(root, "ls-files").split())
    assert tracked == {stacks.MARKER, *(["notes/mine.txt"] if case == "marked" else [])}
    stacks.write(stacks.page_path("projects", "a"), "x", {}, author="lucy", why="write projects/a")
    assert set(_git(root, "ls-files").split()) == tracked | {"projects/a.md"}
