import os
import tempfile
import unittest
from pathlib import Path

from lucytop.lazy.route import decide


class RouteTests(unittest.TestCase):
    def route(self, line, kind="command", **kw):
        return decide(line, kind, kw.pop("cwd", "."), **kw)[0]

    def test_commands_run_without_claude(self):
        for line, kind in [("ls", "command"), ("ls -la", "command"), ("git status", "command"),
                           ("docker ps -a", "command"), ("cd ~/Downloads", "builtin"),
                           ("python3 -m pytest -q", "command"), ("FOO=1 make", ""),
                           ("for f in *.txt; do echo $f; done", "reserved"),
                           ("brew install ripgrep", "command"), ("rm -rf build", "command"),
                           ("./run.sh", ""), ("top", "command")]:
            with self.subTest(line=line):
                self.assertEqual(self.route(line, kind), "run")

    def test_requests_go_to_lazy(self):
        for line, kind in [("why is port 5432 busy", ""), ("show me the running containers", ""),
                           ("what is the folder running lucytop", ""),
                           ("find all large files in downloads", "command"),
                           ("which port is in use", "command"), ("say hello to the world", "command"),
                           ("start an ubuntu container", "")]:
            with self.subTest(line=line):
                self.assertEqual(self.route(line, kind), "ask")

    def test_write_a_command(self):
        for line in ("?? tar up this folder", "how do I find files bigger than 1GB",
                     "what's the command to flush dns", "give me a command for listing ports"):
            with self.subTest(line=line):
                self.assertEqual(self.route(line, ""), "write")

    def test_prefixes_always_win(self):
        self.assertEqual(self.route("? ls -la"), "ask")
        self.assertEqual(self.route("?? ls -la"), "write")

    def test_ambiguous_lines_reach_the_classifier(self):
        for line in ("rm old logs", "kill it", "cat the machine.md", "kill the process on port 3000"):
            with self.subTest(line=line):
                self.assertEqual(self.route(line), "unsure")

    def test_short_replies_continue_a_conversation(self):
        self.assertEqual(self.route("yes", conversation=True), "ask")
        self.assertEqual(self.route("the second one", "", conversation=True), "ask")
        self.assertEqual(self.route("yes"), "run")  # /usr/bin/yes with no conversation pending

    def test_existing_file_counts_as_command_syntax(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "notes").write_text("x")
            self.assertEqual(self.route("cat notes", cwd=tmp), "run")

    def test_invalid_syntax_is_a_request(self):
        self.assertEqual(self.route("what's up with docker", "command"), "ask")

    def test_never_runs_unknown_words(self):
        self.assertEqual(self.route("ubuntu", ""), "ask")
        self.assertEqual(self.route("headless", ""), "ask")


if __name__ == "__main__":
    unittest.main()


def test_lazy_remember_and_forget_local(tmp_path, monkeypatch, capsys):
    """Plan 29 Task 12: `remember …` and `forget …` typed in Lazy are the owner's own acts, handled locally: no model
    call, no classifier, a memory written (or archived) at once; a real command of that name still runs."""
    import io
    import re
    import lucytop.knowledge.memory as lucy_memory
    import lucytop.lazy.terminal as lazy_terminal
    import lucytop.plane.store as store
    from lucytop.lazy.route import decide
    assert decide("remember the backup disk is called Vault", "")[0] == "memory"
    assert decide("forget m:0123456789ab", "")[0] == "memory"
    assert decide("remember", "")[0] != "memory" and decide("remember the thing", "command")[0] != "memory"
    assert decide("? remember the thing", "")[0] == "ask"
    # final review (b): in a conversation the line is a reply first, never a memory act
    assert decide("remember to use 8080", "", ".", True)[0] == "ask"
    assert decide("forget it", "", ".", True)[0] == "ask"
    assert decide("remember to use 8080", "", ".", False)[0] == "memory"
    monkeypatch.setenv("LUCY_SESSION", str(tmp_path))
    monkeypatch.setattr(lazy_terminal, "classify", lambda *a, **k: (_ for _ in ()).throw(AssertionError("classifier")))

    def typed(line):
        monkeypatch.setattr("sys.stdin", io.StringIO(line+"\n"))
        code = lazy_terminal.helper(["--draft"])
        return code, capsys.readouterr().out
    code, out = typed("remember the backup disk is called Vault")
    assert code == 1 and out.startswith("Remembered m:"), out
    mid = re.search(r"m:[0-9a-f]{12}", out).group(0)
    with store.connect() as db:
        row = lucy_memory.get(db, mid)
    assert row["status"] == "active" and row["text"] == "the backup disk is called Vault" and row["sources"] == ["owner"]
    code, out = typed("forget Vault")   # not an id: the matches are listed, nothing is forgotten
    assert code == 1 and mid in out and "forget <id>" in out
    code, out = typed(f"forget {mid}")   # doc 51 ruling (a): the ⚠ names what goes; only "yes" erases
    assert code == 1 and out.startswith("⚠") and f"forget {mid} yes" in out
    with store.connect() as db:
        assert lucy_memory.get(db, mid)["status"] == "active"
    code, out = typed(f"forget {mid} yes")
    assert code == 1 and out.startswith(f"Forgot {mid}")
    with store.connect() as db:
        assert lucy_memory.get(db, mid) is None   # erased everywhere
    code, out = typed("forget m:000000000000")
    assert code == 1 and "No memory" in out
    from lucytop.core.config import ROOT
    assert "remember <text>" in (ROOT/"src/lucytop/lazy/terminal.zsh").read_text()   # the help names them
