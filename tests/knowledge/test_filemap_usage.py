"""The file map, usage scores and per-folder access (plan 29 Task 5, preflight F6/F7/F9-F12/F14). Every root lives under
tmp_path (the scratch HOME and a scratch "opt" folder), tools are fakes first on PATH, the journal is the scratch
store, and any guard check outside tmp_path fails the test. Metadata only: no file content is read but a project's
README head, through the guard. FakeEmbedder only."""
import builtins
import json
import math
import os
import stat as statmod
import time
import types
from pathlib import Path

import pytest

import lucytop.core.config as lucy_config
import lucytop.knowledge.guard as lucy_guard
import lucytop.knowledge.indexers as lucy_indexers
import lucytop.knowledge.indexers.filemap as lucy_index_filemap
import lucytop.knowledge.indexers.usage as lucy_index_usage
import lucytop.knowledge.library as lucy_library
import lucytop.plane.journal as lucy_journal
import lucytop.plane.store as lucy_store

SECRET = "ghp_" + "Z"*36
CONTENT = "contentmarkerqwerty"   # inside files: never read, never stored


def write(path, data=CONTENT):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    (path.write_bytes if isinstance(data, bytes) else path.write_text)(data)
    return path


def script(folder, name, body):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder/name
    path.write_text("#!/bin/sh\n"+body+"\n")
    path.chmod(0o755)
    return path


def later(path, seconds=5):
    t = time.time()+seconds
    os.utime(path, (t, t))


@pytest.fixture
def fm(tmp_path, monkeypatch):
    """Roots: the scratch HOME and tmp_path/opt; fake mdfind, mdls and git (silent unless a test writes their output
    files) first on PATH; the guard may only look inside tmp_path."""
    home = Path(os.environ["HOME"])
    b = types.SimpleNamespace(tmp=tmp_path, home=home, opt=tmp_path/"opt", bin=tmp_path/"bin", log=tmp_path/"tools.log")
    b.opt.mkdir()
    for name in ("mdfind", "mdls", "git"):
        out = tmp_path/f"{name}.out"
        script(b.bin, name, f'echo "{name} $*" >> {b.log}; [ -f {out} ] && cat {out}; exit 0')
    script(b.bin, "mdls", f'echo "mdls $*" >> {b.log}; f="$(eval echo \\${{$#}})"; '
           f'o="{tmp_path}/mdls/$(echo "$f" | tr / _)"; [ -f "$o" ] && cat "$o"; exit 0')
    monkeypatch.setenv("PATH", os.pathsep.join([str(b.bin), os.environ["PATH"]]))
    monkeypatch.delenv("HISTFILE", raising=False)
    b.settings = {"knowledge.roots": [str(home), str(b.opt)]}
    real = lucy_config.get
    monkeypatch.setattr(lucy_config, "get", lambda key, *a: b.settings[key] if key in b.settings else real(key, *a))
    inside, vet = os.path.realpath(tmp_path), lucy_guard._vet

    def only_tmp(path, *a, **k):
        real = os.path.realpath(path)
        assert real == inside or real.startswith(inside+os.sep), f"guard asked about {path}, outside tmp_path"
        return vet(path, *a, **k)
    monkeypatch.setattr(lucy_guard, "_vet", only_tmp)
    b.db = lucy_library.connect(tmp_path/"library"/"knowledge.sqlite3")
    b.run = lambda name="filemap", embedder=None, stop=None: lucy_indexers.run(name, b.db, embedder, stop)
    yield b
    b.db.close()


def rows(db):
    return {r[0]: r[1] for r in db.execute("SELECT path, kind FROM files")}


def dump(db):
    """Every text value stored anywhere in the library."""
    out = []
    for (table,) in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'fts_%'"):
        for row in db.execute(f"SELECT * FROM {table}"):
            out += [str(v) for v in row if isinstance(v, str)]
    return "\n".join(out)


def tree(b):
    h = b.home
    write(h/"notes/todo.md")
    write(h/"notes/plan.txt")
    write(h/".ssh/id_rsa", "-----BEGIN OPENSSH PRIVATE KEY-----")
    write(h/"proj/.env", "TOKEN=x")
    write(h/"proj/server.pem")
    write(h/f"tokens/{SECRET}.txt")
    write(h/"Library/Preferences/com.example.app.plist")
    write(h/"Library/Caches/big.bin")
    write(h/"code/app/node_modules/left-pad/index.js")
    write(h/"code/app/.git/objects/ab/cdef")
    write(h/"code/app/.git/HEAD", "ref: refs/heads/main")
    write(b.opt/"tool/bin/run")
    os.symlink(h/".ssh", h/"keys")             # a symlink into a never-read place
    os.mkfifo(h/"notes/pipe")


# File map ------------------------------------------------------------------------------------------------------------

def test_filemap_metadata_only_no_content(fm, monkeypatch):
    tree(fm)
    opened, listed = [], []
    real_open, real_os_open, real_scandir = builtins.open, os.open, os.scandir
    monkeypatch.setattr(builtins, "open", lambda f, *a, **k: (opened.append(str(f)), real_open(f, *a, **k))[1])
    monkeypatch.setattr(os, "open", lambda f, *a, **k: (opened.append(str(f)), real_os_open(f, *a, **k))[1])
    monkeypatch.setattr(os, "scandir", lambda p=".": (listed.append(str(p)), real_scandir(p))[1])
    counts = fm.run()
    assert counts["errors"] == 0
    found, h = rows(fm.db), fm.home
    assert found[str(h/"notes/todo.md")] == "file" and found[str(h/"notes")] == "dir"
    assert found[str(fm.opt/"tool/bin/run")] == "file"
    assert found[str(h/"Library/Preferences/com.example.app.plist")] == "file"
    for gone in (h/".ssh", h/".ssh/id_rsa", h/"proj/.env", h/"proj/server.pem", h/"tokens"/f"{SECRET}.txt", h/"keys",
                 h/"notes/pipe", h/"Library/Caches", h/"Library/Caches/big.bin", h/"code/app/node_modules",
                 h/"code/app/.git/objects"):
        assert str(gone) not in found, gone
    assert str(h/"code/app/.git/HEAD") in found
    assert not [p for p in listed if ".ssh" in p or "node_modules" in p or "Caches" in p]   # never listed
    data = str(lucy_config.data_dir())
    inside = [p for p in opened if p.startswith(str(fm.tmp)) and "library" not in p and not p.startswith(data)
              and not os.path.isdir(p)]   # the guard opens HOME as a folder (its kernel spelling), never a file
    assert inside == []   # not one file under a root was opened (no project here, so no README either)
    text = dump(fm.db)
    assert CONTENT not in text and SECRET not in text and "id_rsa" not in text and ".ssh" not in text
    st = os.stat(h/"notes/todo.md")
    size, mtime, owner = fm.db.execute("SELECT size, mtime, owner FROM files WHERE path=?", (str(h/"notes/todo.md"),)).fetchone()
    assert (size, mtime) == (st.st_size, st.st_mtime) and owner


def test_filemap_fts_rows_negative_and_searchable(fm, fake_embedder):
    write(fm.home/"notes/quarterly-budget.xlsx")
    write(fm.home/"proj/pyproject.toml")
    fm.run(embedder=fake_embedder)
    hits = fm.db.execute("SELECT rowid, ref, kind FROM fts WHERE fts MATCH 'path:quarterly'").fetchall()
    assert hits and all(r[0] < 0 for r in hits) and hits[0][1] == "file:"+str(fm.home/"notes/quarterly-budget.xlsx")
    assert fm.db.execute("SELECT count(*) FROM fts WHERE rowid>0").fetchone()[0] == \
        fm.db.execute("SELECT count(*) FROM chunks").fetchone()[0] > 0   # project chunks keep positive rowids
    assert fm.db.execute("SELECT count(*) FROM fts WHERE rowid<0").fetchone()[0] == \
        fm.db.execute("SELECT count(*) FROM files").fetchone()[0]


def test_filemap_incremental_by_dir_mtime(fm, monkeypatch):
    tree(fm)
    fm.run()
    listed, real = [], os.scandir
    monkeypatch.setattr(os, "scandir", lambda p=".": (listed.append(str(p)), real(p))[1])
    fm.run()
    assert listed == []   # nothing changed: no folder is listed again
    write(fm.home/"notes/new.md")
    (fm.home/"notes/plan.txt").unlink()
    later(fm.home/"notes")
    fm.run()
    assert listed == [str(fm.home/"notes")]
    found = rows(fm.db)
    assert str(fm.home/"notes/new.md") in found and str(fm.home/"notes/plan.txt") not in found
    assert not fm.db.execute("SELECT 1 FROM fts WHERE ref=?", ("file:"+str(fm.home/"notes/plan.txt"),)).fetchone()
    # a removed folder goes with everything under it
    import shutil
    shutil.rmtree(fm.home/"code")
    later(fm.home)
    fm.run()
    assert not [p for p in rows(fm.db) if p.startswith(str(fm.home/"code"))]
    assert not fm.db.execute("SELECT 1 FROM fts WHERE ref LIKE ?", ("file:"+str(fm.home/"code")+"%",)).fetchone()


def test_filemap_config_change_rewalks(fm):
    tree(fm)
    fm.run()
    assert str(fm.home/"notes/todo.md") in rows(fm.db)
    fm.settings["knowledge.exclude"] = lucy_config.get("knowledge.exclude")+["notes"]
    fm.run()
    assert not [p for p in rows(fm.db) if "/notes" in p]
    fm.settings["knowledge.roots"] = [str(fm.opt)]
    fm.run()
    assert all(p.startswith(str(fm.opt)) for p in rows(fm.db))


def test_filemap_stop_bounded(fm):
    tree(fm)
    for i in range(30):
        write(fm.home/f"many/f{i}.txt")
    fm.settings["knowledge.walk_batch"] = 10
    calls = []
    counts = fm.run(stop=lambda: calls.append(1) or len(calls) > 1)
    assert counts["removed"] == 0
    assert len(calls) >= 2 and len(rows(fm.db)) < 40   # stopped early
    fm.run()
    assert len([p for p in rows(fm.db) if "/many/" in p]) == 30   # the next pass completes it


def test_filemap_dataless_refused(fm, monkeypatch):
    write(fm.home/"cloud/here.txt")
    write(fm.home/"cloud/placeholder.txt")
    write(fm.home/"remote/inside.txt")
    real = os.lstat

    def lstat(path, *a, **k):
        st = real(path, *a, **k)
        if os.fspath(path).endswith(("placeholder.txt", "remote")):
            return types.SimpleNamespace(**{**{n: getattr(st, n) for n in dir(st) if n.startswith("st_")},
                                            "st_flags": lucy_guard.SF_DATALESS})
        return st
    monkeypatch.setattr(os, "lstat", lstat)
    monkeypatch.setattr(lucy_index_filemap, "_entry_stat", lambda entry: lstat(entry.path))
    fm.run()
    found = rows(fm.db)
    assert str(fm.home/"cloud/here.txt") in found
    assert str(fm.home/"cloud/placeholder.txt") not in found and str(fm.home/"remote") not in found
    assert str(fm.home/"remote/inside.txt") not in found


def test_project_doc_for_marker_dirs(fm, fake_embedder, monkeypatch):
    proj = fm.home/"code/lucy"
    write(proj/"pyproject.toml", "[project]\nname='lucy'")
    write(proj/"README.md", f"# Lucy\n\nA dashboard for the terminal. token {SECRET}\n" + "more words " * 2000)
    for i in range(3):
        write(proj/f"src/m{i}.py")
    write(proj/"docs/guide.md")
    write(fm.home/"plain/notes.txt")
    reads, real = [], lucy_guard.read
    monkeypatch.setattr(lucy_guard, "read", lambda p, *a, **k: (reads.append(str(p)), real(p, *a, **k))[1])
    fm.run(embedder=fake_embedder)
    assert reads == [str(proj/"README.md")]   # the README head is the only content read, through the guard
    got = fm.db.execute("SELECT id, kind, source, ref, title, hard FROM docs").fetchall()
    assert got == [("project:"+str(proj), "project", "filemap", str(proj), "lucy", 1)]
    text = "\n".join(r[0] for r in fm.db.execute("SELECT text FROM chunks"))
    assert str(proj) in text and "py 3" in text and "md 2" in text and "A dashboard for the terminal" in text
    assert SECRET not in text and len(text) < 3000   # masked, and only the head
    assert fm.db.execute("SELECT count(*) FROM vecs").fetchone()[0] >= 1   # embedded
    meta = json.loads(fm.db.execute("SELECT meta FROM docs").fetchone()[0])
    assert meta["languages"]["py"] == 3 and meta["markers"] == ["pyproject.toml"]
    # unchanged: not read or embedded again
    reads.clear()
    calls = len(fake_embedder.calls)
    fm.run(embedder=fake_embedder)
    assert reads == [] and len(fake_embedder.calls) == calls
    # the marker goes: so does the doc
    (proj/"pyproject.toml").unlink()
    later(proj)
    fm.run(embedder=fake_embedder)
    assert fm.db.execute("SELECT count(*) FROM docs").fetchone()[0] == 0


def test_eperm_folder_skipped_and_reported(fm):
    tree(fm)
    docs = fm.home/"Documents"
    write(docs/"private.txt")
    docs.chmod(0)
    try:
        counts = fm.run()
        assert lucy_library.meta(fm.db, "access.Documents") == "needed"
        found = rows(fm.db)
        assert str(docs/"private.txt") not in found and str(fm.home/"notes/todo.md") in found   # the rest indexed
        assert counts["errors"] == 0
    finally:
        docs.chmod(0o755)
    later(docs)
    fm.run()
    assert lucy_library.meta(fm.db, "access.Documents") is None   # cleared by a later walk that succeeds
    assert str(docs/"private.txt") in rows(fm.db)


def secrets_home(fm):
    """Never-read places in the scratch HOME, each holding one file."""
    h = fm.home
    for rel in (".aws/credentials", ".gnupg/pubring.kbx", "Library/Mail/V10/msg.emlx", "Library/Messages/chat.db",
                "Library/Caches/c.bin"):
        write(h/rel)
    write(h/"notes/ok.md")
    write(h/"Library/Preferences/com.example.plist")


NEVER_BITS = (".aws", ".gnupg", "Library/Mail", "Library/Messages", "Library/Caches")


def spied_scandir(monkeypatch):
    listed, real = [], os.scandir
    monkeypatch.setattr(os, "scandir", lambda p=".": (listed.append(str(p)), real(p))[1])
    return listed


def assert_never_bits_absent(fm, listed):
    found = rows(fm.db)
    for bit in NEVER_BITS:
        assert not [p for p in found if bit in p], (bit, [p for p in found if bit in p])
        assert not [p for p in listed if bit in p], bit


def test_symlinked_root_walked_under_its_real_path(fm, monkeypatch):
    secrets_home(fm)
    link = fm.tmp/"other/link"
    link.parent.mkdir()
    link.symlink_to(fm.home)
    fm.settings["knowledge.roots"] = [str(link), str(fm.tmp/"other")]
    listed = spied_scandir(monkeypatch)
    assert fm.run()["errors"] == 0
    assert_never_bits_absent(fm, listed)
    found = rows(fm.db)
    assert str(fm.home/"notes/ok.md") in found and not [p for p in found if p.startswith(str(link))]


def test_alias_root_never_lists_never_read_places(fm, monkeypatch):
    """A firmlink-style alias (/System/Volumes/Data/...): simulated by a symlink the guard's canonical spelling does not
    resolve, so only the (dev, ino) checks stand between the walk and HOME's never-read places."""
    secrets_home(fm)
    data = fm.tmp/"Data"
    data.symlink_to(fm.tmp)   # Data/home is HOME, spelled otherwise
    monkeypatch.setattr(lucy_guard, "checked_path", lambda path, *a, **k: os.path.normpath(os.fspath(path)))
    for root in ([str(data)], [str(data/"home")], [str(data/"home/.aws")], [str(data/"home/Library")]):
        fm.settings["knowledge.roots"] = root
        listed = spied_scandir(monkeypatch)
        assert fm.run()["errors"] == 0
        assert_never_bits_absent(fm, listed)
        assert not [p for p in rows(fm.db) if p.startswith(str(data/"home"))]
        if root == [str(data)]:
            assert str(data/"opt") in rows(fm.db)   # the alias was walked: only HOME under it was refused
        if root == [str(data/"home/Library")]:
            assert str(fm.home/"Library/Preferences") in rows(fm.db)
    fm.settings["knowledge.roots"] = [str(data/"home")]   # the alias of HOME itself is walked as HOME
    fm.run()
    assert str(fm.home/"notes/ok.md") in rows(fm.db)


def test_symlinks_inside_a_root_into_never_read_places(fm, monkeypatch):
    secrets_home(fm)
    for name, target in (("aws", ".aws"), ("gnupg", ".gnupg"), ("mail", "Library/Mail"), ("msgs", "Library/Messages")):
        (fm.opt/name).symlink_to(fm.home/target)
    listed = spied_scandir(monkeypatch)
    assert fm.run()["errors"] == 0
    assert_never_bits_absent(fm, listed)
    assert not [p for p in rows(fm.db) if p.startswith(str(fm.opt)+"/") and os.path.basename(p) in ("aws", "gnupg", "mail", "msgs")]


class Counting:
    def __init__(self, it, counter):
        self.it, self.counter = it, counter

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.it.close()

    def __iter__(self):
        return self

    def __next__(self):
        item = next(self.it)
        self.counter.append(item.name)
        return item


def test_huge_folder_read_in_chunks_and_resumed(fm, monkeypatch):
    big = fm.opt/"big"
    for i in range(50):
        write(big/f"f{i:02}.txt")
    fm.settings.update({"knowledge.roots": [str(fm.opt)], "knowledge.walk_batch": 10})
    read, real = [], os.scandir
    monkeypatch.setattr(os, "scandir", lambda p=".": Counting(real(p), read))
    calls = []
    fm.run(stop=lambda: calls.append(1) or len(calls) >= 3)   # stops at the 30th entry looked at
    inbig = [p for p in rows(fm.db) if p.startswith(str(big)+"/")]
    assert len(read) <= 31   # never one giant listing: read lazily and left where the stop came
    assert 10 <= len(inbig) < 50   # the chunks read before the stop were written
    assert lucy_library.meta(fm.db, "filemap.partial") == str(big)
    assert fm.db.execute("SELECT mtime FROM files WHERE path=?", (str(big),)).fetchone()[0] is None
    stats, real_stat = [], lucy_index_filemap._entry_stat
    monkeypatch.setattr(lucy_index_filemap, "_entry_stat", lambda e: (stats.append(e.name), real_stat(e))[1])
    fm.run()
    assert len([p for p in rows(fm.db) if p.startswith(str(big)+"/")]) == 50
    assert len([n for n in stats if n.startswith("f")]) == 50-len(inbig)   # resumed: the rows written are not stat'ed again
    assert lucy_library.meta(fm.db, "filemap.partial") is None
    assert fm.db.execute("SELECT mtime FROM files WHERE path=?", (str(big),)).fetchone()[0] == os.lstat(big).st_mtime


# Usage ---------------------------------------------------------------------------------------------------------------

NOW = 2_000_000_000.0


def files_for_usage(fm):
    h = fm.home
    names = {k: write(h/f"work/{k}.txt") for k in ("spot", "journal", "shell", "git", "all", "none")}
    write(h/"repo/.git/HEAD", "ref: refs/heads/main")
    names["tracked"] = write(h/"repo/src/tracked.py")
    for p in names.values():
        os.utime(p, (NOW, NOW))
    return names


def mdls_out(fm, path, count, used):
    write(fm.tmp/"mdls"/str(path).replace("/", "_"),
          f'kMDItemLastUsedDate = {used}\nkMDItemUseCount     = {count}\n')


def score(fm, path):
    row = fm.db.execute("SELECT score FROM files WHERE path=?", (str(path),)).fetchone()
    return row[0] if row else None


def test_usage_score_combines_signals(fm):
    f = files_for_usage(fm)
    fm.run()
    fm.settings.update({"knowledge.usage.w_spot": 1.0, "knowledge.usage.w_journal": 2.0, "knowledge.usage.w_shell": 3.0,
                        "knowledge.usage.w_git": 4.0, "knowledge.usage.half_life_days": 10, "knowledge.usage.days": 30})
    day = 86400
    used = time.strftime("%Y-%m-%d %H:%M:%S +0000", time.gmtime(NOW-10*day))   # one half-life ago
    write(fm.tmp/"mdfind.out", f"{f['spot']}\n{f['all']}\n/nowhere/else.txt\n{fm.home}/.ssh/id_rsa\n")
    mdls_out(fm, f["spot"], 3, used)
    mdls_out(fm, f["all"], 1, used)
    with lucy_store.connect() as db:
        lucy_journal.record_now(db, "lucy-claude", "action", "read a file", refs={"read": str(f["journal"])}, at=NOW)
        lucy_journal.record_now(db, "lazy", "output", "x", refs={"files": [str(f["all"]), "file:"+str(f["all"])]}, at=NOW-10*day)
        db.commit()
    write(fm.home/".zsh_history", f": {int(NOW)}:0;vim {f['shell']}\n: {int(NOW)}:0;cat {f['all']} | wc\n")
    write(fm.tmp/"git.out", "src/tracked.py\n\nsrc/gone.py\n")
    counts = lucy_index_usage.Usage().run(fm.db, None, now=NOW)
    assert counts["errors"] == 0
    assert score(fm, f["spot"]) == pytest.approx(1.0*math.log1p(3)*0.5)
    assert score(fm, f["journal"]) == pytest.approx(2.0*1)
    assert score(fm, f["shell"]) == pytest.approx(3.0*1)
    assert score(fm, f["tracked"]) == pytest.approx(4.0*1)   # mtime NOW: no decay
    assert score(fm, f["all"]) == pytest.approx(math.log1p(1)*0.5 + 2.0*0.5 + 3.0)   # one read per entry
    assert score(fm, f["none"]) == 0
    log = (fm.tmp/"tools.log").read_text()
    assert f"mdfind kMDItemUseCount >= 1 -onlyin {fm.home}" in log
    assert f"git -c core.fsmonitor= -c log.showSignature=false -C {fm.home/'repo'} log" in log
    assert "id_rsa" not in log and "/nowhere" not in log   # paths mdfind returns are re-vetted before mdls
    assert f"mdls -name kMDItemUseCount -name kMDItemLastUsedDate {f['spot']}" in log and "kMDItemTextContent" not in log
    assert CONTENT not in dump(fm.db)
    # a later pass with no signals left zeroes the scores
    for name in ("mdfind.out", "git.out"):
        (fm.tmp/name).unlink()
    (fm.home/".zsh_history").unlink()
    lucy_index_usage.Usage().run(fm.db, None, now=NOW+400*day)
    assert score(fm, f["spot"]) == 0 and score(fm, f["shell"]) == 0


def test_mdls_output_parsed_strictly():
    date = "2026-12-01 10:00:00 +0000"
    ok = lucy_index_usage.spotlight_fields(f"kMDItemLastUsedDate = {date}\nkMDItemUseCount     = 3\n")
    assert ok[0] == 3 and ok[1] is not None
    for out in (f"kMDItemLastUsedDate = {date}\nkMDItemUseCount = 3\nkMDItemUseCount = 999\n",   # a key twice voids it
                "kMDItemUseCount = 999 and more text\n", "kMDItemUseCount = -5\n", "kMDItemUseCount = (null)\n"):
        assert lucy_index_usage.spotlight_fields(out)[0] == 0, out
    assert lucy_index_usage.spotlight_fields(f"notes: kMDItemUseCount = 999\n  kMDItemUseCount = 999\nkMDItemUseCount = 2\n")[0] == 2
    assert lucy_index_usage.spotlight_fields("kMDItemLastUsedDate = soon\n")[1] is None


def test_usage_mdls_injection_never_sets_a_score(fm):
    f = files_for_usage(fm)
    fm.run()
    fm.settings.update({"knowledge.usage.w_journal": 0, "knowledge.usage.w_shell": 0, "knowledge.usage.w_git": 0})
    write(fm.tmp/"mdfind.out", f"{f['spot']}\n{f['all']}\n")
    write(fm.tmp/"mdls"/str(f["spot"]).replace("/", "_"),
          'kMDItemDisplayName = "x"\nkMDItemUseCount = 999\n"README text\nkMDItemUseCount = 1\n')
    write(fm.tmp/"mdls"/str(f["all"]).replace("/", "_"), 'Some text kMDItemUseCount = 999 inside\nkMDItemUseCount = (null)\n')
    lucy_index_usage.Usage().run(fm.db, None, now=NOW)
    assert score(fm, f["spot"]) == 0 and score(fm, f["all"]) == 0


def test_usage_checks_stop_on_every_journal_entry_and_history_line(fm):
    f = files_for_usage(fm)
    fm.run()
    fm.settings.update({"knowledge.usage.w_spot": 0, "knowledge.usage.w_git": 0})
    with lucy_store.connect() as db:
        for i in range(20):
            lucy_journal.record_now(db, "lazy", "output", f"x{i}", refs={"read": str(f["journal"])}, at=NOW-i)
        db.commit()
    write(fm.home/".zsh_history", "".join(f"vim {f['shell']}\n" for _ in range(100)))
    calls = []
    lucy_index_usage.Usage().run(fm.db, lambda: calls.append(1) and False, now=NOW)
    assert len(calls) >= 20+100   # once per journal entry and per history line (and between signals)
    assert score(fm, f["shell"]) == pytest.approx(100.0)
    fm.db.execute("UPDATE files SET score=NULL")
    calls.clear()
    counts = lucy_index_usage.Usage().run(fm.db, lambda: (calls.append(1), len(calls) > 25)[1], now=NOW)
    assert 26 <= len(calls) <= 28 and counts["changed"] == 0   # stopped inside the history: nothing written
    assert score(fm, f["shell"]) is None and score(fm, f["journal"]) is None


def test_usage_is_a_pass_in_the_registry(fm):
    assert "filemap" in lucy_indexers.REGISTRY and "usage" in lucy_indexers.REGISTRY
    assert hasattr(lucy_indexers.REGISTRY["filemap"], "discover")
    assert not hasattr(lucy_indexers.REGISTRY["usage"], "discover")
    counts = fm.run("usage")
    assert set(counts) >= {"seen", "changed", "removed", "errors"} and fm.db.execute("SELECT count(*) FROM docs").fetchone()[0] == 0


def test_usage_missing_tools_counted_not_fatal(fm, monkeypatch):
    f = files_for_usage(fm)
    fm.run()
    for name in ("mdfind", "mdls", "git"):
        (fm.bin/name).unlink()
    monkeypatch.setenv("PATH", str(fm.bin))   # no tools at all
    write(fm.home/".zsh_history", f"vim {f['shell']}\n")
    counts = lucy_index_usage.Usage().run(fm.db, None, now=NOW)
    assert counts["errors"] >= 2 and score(fm, f["shell"]) > 0


def test_shell_history_tokens_only(fm):
    f = files_for_usage(fm)
    fm.run()
    write(fm.home/".zsh_history",
          f": {int(NOW)}:0;scp {fm.home}/.ssh/id_rsa remote:/tmp && echo topsecretphrase\n"
          f": {int(NOW)}:0;cd {fm.home/'work'} && less {f['shell']}\n"
          f"plain line without time {f['shell']} ; rm -rf ~/work/none.txt\n")
    lucy_index_usage.Usage().run(fm.db, None, now=NOW)
    assert score(fm, f["shell"]) == pytest.approx(2.0, rel=0.01)   # two mentions (the timeless one counts undecayed)
    assert score(fm, f["none"]) > 0                                 # ~/ tokens count too
    assert score(fm, fm.home/"work") > 0                            # a folder mentioned is a folder used
    text = dump(fm.db)
    assert "topsecretphrase" not in text and "scp" not in text and "less " not in text and "id_rsa" not in text


def test_shell_history_secrets_never_stored(fm):
    f = files_for_usage(fm)
    write(fm.home/f"work/{SECRET}.txt")
    fm.run()
    write(fm.home/".zsh_history", f"export GITHUB_TOKEN={SECRET}\ncat {fm.home}/work/{SECRET}.txt {f['shell']}\n")
    hist = fm.home/".zsh_history"
    lucy_index_usage.Usage().run(fm.db, None, now=NOW)
    assert SECRET not in dump(fm.db) and score(fm, f["shell"]) > 0
    assert hist.read_text().count(SECRET) == 2   # read only, never rewritten


def test_shell_history_histfile_and_tail(fm, monkeypatch):
    f = files_for_usage(fm)
    fm.run()
    hist = write(fm.tmp/"hist/other_history", "x"*4000 + f"\nvim {f['shell']}\n")
    monkeypatch.setenv("HISTFILE", str(hist))
    fm.settings["knowledge.max_file_kb"] = 1   # a history bigger than the cap: only its last KB is read
    lucy_index_usage.Usage().run(fm.db, None, now=NOW)
    assert score(fm, f["shell"]) == pytest.approx(1.0)
    with pytest.raises(lucy_guard.Refused):
        lucy_guard.read(hist)   # a plain read still refuses it
    assert lucy_guard.read(hist, tail=True).endswith(f"vim {f['shell']}\n".encode())
    assert len(lucy_guard.read(hist, tail=True)) <= 1024
    with pytest.raises(lucy_guard.Refused):
        lucy_guard.read(write(fm.home/".ssh/id_rsa"), tail=True)


def test_filemap_usage_tunables_in_schema_and_readme():
    schema = lucy_config.schema()
    readme = (lucy_config.ROOT/"config/README.md").read_text(encoding="utf-8")
    for key in ("roots", "exclude", "project_markers", "readme_chars", "project_scan", "usage.w_spot", "usage.w_journal",
                "usage.w_shell", "usage.w_git", "usage.half_life_days", "usage.days", "usage.spot_files", "usage.max_repos",
                "usage.journal_rows"):
        entry = schema[f"lucytop.yaml:knowledge.{key}"]
        value = lucy_config.get("knowledge."+key)
        assert lucy_config.validate_value(entry, value) == value
        assert f"`{key}`" in readme or f"`{key.split('.')[-1]}`" in readme, key
    assert lucy_config.get("knowledge.roots") == ["~", "/Applications", "/opt/homebrew", "/usr/local"]

