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
VALUES = {"paths": ["projects/a.md", "-x.md"], "who": "lucy", "message": "lucy: write projects/a", "src": "ideas/a.md",
          "dst": "archive/ideas/a.md", "n": "5", "rev": "0123abc", "path": "projects/a.md"}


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
                      "ENV": list(stackgit.ENV), "REV": stackgit.REV.pattern}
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


@pytest.mark.real_tools("git")
@pytest.mark.parametrize("author", [*stacks.AUTHORS, *sorted(REFUSED)])
def test_commit_author_per_writer(folder, author):
    if author in REFUSED:
        with pytest.raises(stacks.Refused):
            REFUSED[author](stacks.folder())
        return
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


ADOPTION = {"empty": (lambda root: root, True), "marked": (_marked, True), "target_exists_unmarked": (_target_exists, False),
            "foreign_repo": (_foreign_repo, False), "non_empty_unmarked": (_unmarked, False)}


@pytest.mark.real_tools("git")
@pytest.mark.parametrize("case", sorted(ADOPTION))
def test_foreign_repo_never_adopted(folder, case):
    make, adopted = ADOPTION[case]
    make(folder)
    root = stacks.folder()
    if not adopted:
        before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
        with pytest.raises(stacks.Refused, match="not adopted|never adopted"):
            stackgit.ensure()
        for act in (lambda: stacks.write(stacks.page_path("projects", "a"), "x", {}, author="owner", why="x"),
                    lambda: stacks.archive(stacks.page_path("projects", "a"), author="owner")):
            with pytest.raises(stacks.Refused, match="not adopted|never adopted"):   # refused before the disk
                act()
        assert {p: p.read_bytes() for p in root.rglob("*") if p.is_file()} == before
        assert not (root/stacks.MARKER).exists()
        assert case != "foreign_repo" or _git(root, "status", "--porcelain", "--untracked-files=no") == ""
        return
    stackgit.ensure()
    stackgit.ensure()   # idempotent
    assert (root/stacks.MARKER).is_file()
    tracked = set(_git(root, "ls-files").split())
    assert tracked == {stacks.MARKER, *(["notes/mine.txt"] if case == "marked" else [])}
    stacks.write(stacks.page_path("projects", "a"), "x", {}, author="lucy", why="write projects/a")
    assert set(_git(root, "ls-files").split()) == tracked | {"projects/a.md"}
