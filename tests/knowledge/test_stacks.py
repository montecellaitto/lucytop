"""Plan 42 T1: Stacks pages: confined paths, owner-only kinds and fields, masking before the disk, archive never
deletes, stale writes refused, logs refused. A scratch Stacks folder only (never the data folder's real one)."""
import os
from pathlib import Path

import pytest

import lucytop.knowledge.stacks as stacks

SECRET = "ghp_abcdefghijklmnopqrstuvwxyz0123456789"
LOG = "\n".join(f"2026-12-14T10:00:{n:02d}Z cpu={n}% mem=40% load=1.{n}" for n in range(12))


@pytest.fixture
def folder(tmp_path, settings):
    root = tmp_path/"stacks"
    settings(**{"stacks.folder": str(root)})
    return root


def _symlink_out(root, tmp_path):
    outside = tmp_path/"outside"
    outside.mkdir()
    stacks.folder()   # made private on first use
    (root/"projects").symlink_to(outside)
    return stacks.page_path("projects", "escape")


def _never_read(settings):
    settings(**{"stacks.folder": str(Path.home()/".ssh"/"stacks")})
    return stacks.page_path("projects", "a")


def _seed(author="owner", **meta):
    return stacks.write(stacks.page_path("projects", "seed"), "notes", meta, author=author, why="seed")


REFUSED = {
    "dotdot": lambda root, tmp, settings: stacks.page_path("projects", "../people/x"),
    "absolute": lambda root, tmp, settings: stacks.page_path("projects", "/etc/passwd"),
    "dash": lambda root, tmp, settings: stacks.page_path("projects", "-x"),
    "symlink": lambda root, tmp, settings: _symlink_out(root, tmp),
    "unknown_kind": lambda root, tmp, settings: stacks.page_path("secrets", "a"),
    "never_read_folder": lambda root, tmp, settings: _never_read(settings),
    "unknown_author": lambda root, tmp, settings: _seed(author="claude"),
    # owner-only (safety amendment, people/ ruling): instructions/ and cloud: allowed
    "instructions_by_lucy": lambda root, tmp, settings: stacks.write(
        stacks.page_path("instructions", "restart"), "how to", {}, author="lucy", why="x"),
    "cloud_set_by_luke": lambda root, tmp, settings: _seed(author="luke", cloud="allowed"),
    "cloud_removed_by_lucy": lambda root, tmp, settings: (_seed(cloud="allowed"), _seed(author="lucy", cloud=None)),
    # owner: "stacks are like books and journals and projects not logs" (the owner too)
    "log_like_by_owner": lambda root, tmp, settings: stacks.write(
        stacks.page_path("research", "readings"), LOG, {}, author="owner", why="x"),
}


@pytest.mark.parametrize("case", sorted(REFUSED))
def test_page_paths_confined(folder, tmp_path, settings, case):
    with pytest.raises(stacks.Refused) as got:
        REFUSED[case](folder, tmp_path, settings)
    if case == "log_like_by_owner":
        assert str(got.value) == stacks.LOG_REFUSAL
    assert not (tmp_path/"outside").exists() or not any((tmp_path/"outside").iterdir())
    if case not in ("never_read_folder", "symlink"):   # the owner may do what a voice may not; a normal page works
        page = stacks.page_path("instructions", "restart")
        stacks.write(page, "Restart the collector with kickstart.", {"cloud": "allowed"}, author="owner", why="ok")
        assert stacks.read(page).meta["cloud"] == "allowed"
        assert stacks.page_path("projects", "LucyTop beta").name == "LucyTop beta.md"


def test_write_masks_before_disk(folder):
    page = stacks.page_path("projects", "beta")
    stacks.write(page, f"the token is {SECRET}\n", {"title": f"beta {SECRET}", "tags": [SECRET]}, author="lucy",
                 why=f"note {SECRET}")
    raw = page.read_bytes()
    assert SECRET.encode() not in raw and b"[redacted]" in raw
    got = stacks.read(page)
    assert got.meta["created"]["by"] == got.meta["updated"]["by"] == "lucy" and got.meta["kind"] == "projects"
    assert SECRET not in got.body and SECRET not in str(got.meta)
    assert stat_mode(page) == 0o600


def stat_mode(path):
    return os.stat(path).st_mode & 0o777


def test_archive_moves_never_deletes(folder):
    pages = [stacks.page_path("ideas", n) for n in ("a", "b")]
    for p in pages:
        stacks.write(p, "an idea", {}, author="luke", why="idea")

    def count():
        return sum(1 for p in folder.rglob("*.md"))
    before = count()
    moved = stacks.archive(pages[0], author="lucy")
    assert count() == before and not pages[0].exists()
    assert moved.relative_to(folder).parts[:2] == ("archive", "ideas")
    assert stacks.read(moved).meta["status"] == "archived" and stacks.read(moved).body.strip() == "an idea"
    stacks.write(pages[0], "again", {}, author="luke", why="idea")
    second = stacks.archive(pages[0], author="lucy")   # a second archive of the same name is numbered, never replaces
    assert second != moved and moved.exists() and count() == before+1
    with pytest.raises(stacks.Refused):
        stacks.write(moved, "edit", {}, author="owner", why="x")   # archived pages are read-only


def test_edit_refused_on_stale_base(folder):
    page = stacks.page_path("projects", "beta")
    first = stacks.write(page, "one", {}, author="owner", why="1", base="")
    second = stacks.write(page, "two", {}, author="lucy", why="2", base=first)
    with pytest.raises(stacks.Refused, match="stale"):
        stacks.write(page, "three", {}, author="luke", why="3", base=first)
    with pytest.raises(stacks.Refused, match="stale"):
        stacks.write(stacks.page_path("projects", "beta"), "new", {}, author="owner", why="x", base="")
    assert stacks.read(page).sha == second and stacks.read(page).body.strip() == "two"
    other = stacks.page_path("people", "owner")
    stacks.write(other, "prefers short answers", {}, author="owner", why="profile")
    linked = stacks.link(page, other, author="librarian")
    got = stacks.read(page)
    assert got.sha == linked and got.meta["links"] == ["people/owner"] and stacks.wikilinks(got.body) == ["people/owner"]
