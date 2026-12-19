import unittest
from unittest.mock import patch
import pytest
from pathlib import Path
import tempfile
import time
import lucytop.lazy.terminal as lazy


@pytest.fixture(autouse=True)
def daemon_child_relay(monkeypatch):
    # These tests exercise the existing inner relay; daemon client lifetime is covered in tests/plane/.
    monkeypatch.setenv("LUCY_DAEMON_TERMINAL", "1")


class LazyTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.folder=Path(temp.name)
        self.s=lazy.Session(temp.name)
        self.addCleanup(temp.cleanup)
        self.addCleanup(self.s.close)
        self.context=patch("lucytop.lazy.terminal.context",return_value={}).start()
        patch.object(lazy.lucy_config,"claude_cli",return_value=None).start()  # no provider unless a test gives a fake
        self.addCleanup(patch.stopall)

    def wait(self):
        for _ in range(200):
            if self.s.mode=="Thinking":
                self.s.review()
            if self.s.mode=="Running":
                self.s.poll()
            if self.s.mode not in ("Running","Thinking"):
                return
            time.sleep(.01)
        self.fail("Timeout")

    def test_proposal_edit_and_persistence(self):
        cli=self.folder/"fake"
        cli.write_text("""#!/usr/bin/env python3
import json,sys
if json.load(sys.stdin)["scratchpad"]:
    print("FINDING Destination supplied")
    print("COMMAND echo WRONG")
else:
    print("PLAN Prepare directory change")
    print("READY")
""")
        cli.chmod(0o700)
        patch.object(lazy.lucy_config,"claude_cli",return_value=str(cli)).start()
        self.s.ask("move to downloads")
        self.s.execute("echo early")
        self.wait()
        self.assertEqual(self.s.mode,"Review")
        self.assertIsNone(self.s.shell)
        self.s.execute("cd "+str(self.folder)+" && export DEMO=works")
        self.wait()
        self.assertTrue(Path(self.s.cwd).samefile(self.folder))
        self.s.ask(":echo $DEMO")
        self.s.execute(self.s.last)
        self.wait()
        self.assertEqual(list(self.s.output),["works"])

    def test_cancel_and_stale(self):
        self.s.ask(":pwd")
        self.s.cancel()
        self.s.execute("pwd")
        self.assertIsNone(self.s.shell)
        self.s.ask(":pwd")
        self.s.target={"time":time.time(),"panel":"Apps"}
        self.s.execute("pwd")
        self.assertIsNone(self.s.shell)

    def test_invalid(self):
        for value in ("echo a\necho b","echo '","\x1b[1mfoo",""):
            with self.assertRaises(ValueError):
                lazy.proposal(value)
        self.assertEqual(lazy.proposal("ASK Which file?")[0],"Ask")

    @pytest.mark.real_tools("seq")
    def test_feed(self):
        self.s.ask(":printf 'token=abc\\n'; seq 1 500; false")
        self.s.execute(self.s.last)
        self.wait()
        self.assertEqual(self.s.history[-1]["exit"],"1")
        self.assertEqual(self.s.count,501)
        self.assertNotIn("token=abc",self.s.path.read_text())
        self.assertNotIn("token=abc",(self.folder/"activity.log").read_text())

    def test_local_routing(self):
        for command in ("pwd","cd ~/Downloads","ls -la | head","echo hello && pwd","FOO=1 env","./tool","/bin/ls"):
            self.s.ask(command)
            self.assertEqual((self.s.mode,self.s.last),("Review",command))
            self.assertIsNone(self.s.shell)
            self.s.cancel()
        self.context.assert_not_called()
        self.assertFalse(lazy.local_command("go to Downloads",self.s.cwd))
        self.assertFalse(lazy.local_command("show me running containers",self.s.cwd))

    def test_session_alias(self):
        self.s.ask("alias mypwd=pwd")
        self.s.execute(self.s.last)
        self.wait()
        self.s.ask("mypwd")
        self.assertEqual(self.s.mode,"Review")
        self.s.execute(self.s.last)
        self.wait()
        self.assertTrue(self.s.history[-1]["local"])
        self.assertEqual(list(self.s.output),[self.s.cwd])

def _marked(mark):
    """Pids of processes whose environment carries LUCY_TEST_MARK=mark (Linux /proc, else ps -E)."""
    import os,subprocess,shutil
    needle=f"LUCY_TEST_MARK={mark}".encode()
    if Path("/proc/self/environ").exists():
        found=[]
        for entry in Path("/proc").iterdir():
            if entry.name.isdigit():
                try:
                    if needle in (entry/"environ").read_bytes():
                        found.append(int(entry.name))
                except OSError:
                    pass
        return [p for p in found if p!=os.getpid()]
    ps=shutil.which("ps") or "/bin/ps"
    try:
        out=subprocess.run([ps,"-Eww","-ax","-o","pid=,command="],capture_output=True,timeout=5).stdout
    except (OSError,subprocess.TimeoutExpired):
        return []
    return [int(line.split()[0]) for line in out.splitlines() if needle in line and int(line.split()[0])!=os.getpid()]


def reap_marked(mark,wait=5):
    """SIGKILL every marked process until none is left; False if some survive wait seconds."""
    import os,signal
    deadline=time.monotonic()+wait
    while time.monotonic()<deadline:
        pids=_marked(mark)
        if not pids:
            return True
        for pid in pids:
            try:
                os.kill(pid,signal.SIGKILL)
            except (ProcessLookupError,PermissionError):
                pass
        time.sleep(.05)
    return not _marked(mark)


class NativeTerminalTests(unittest.TestCase):
    """The real Lazy shell (a pty relay, zsh): each test that starts it is marked slow. test_output_excerpt and
    test_masking_never_changes_routing_or_the_command_run are pure unit tests and run by default."""
    def test_output_excerpt(self):
        self.assertEqual(lazy.output_excerpt(b"\x1b[31merror\x1b[0m\r\ntoken=abc"),"error\ntoken=[redacted]")
        self.assertNotIn("hidden",lazy.output_excerpt(b"\x1b[?1049hhidden"))
        excerpt=lazy.output_excerpt(b"start"+b"x"*9000+b"end")
        self.assertTrue(excerpt.endswith("end"))
        self.assertNotIn("start",excerpt)

    def _relay(self, tmp, mark):
        """Lazy's relay on a pty with HOME=tmp, a fake claude that touches tmp/called, and every descendant marked."""
        import os,pty,subprocess,sys
        fake=Path(tmp)/"claude"
        fake.write_text(f"#!{sys.executable}\nfrom pathlib import Path\nPath({tmp!r},'called').touch()\nprint('NO')\n")
        fake.chmod(0o700)
        (Path(tmp)/".zshrc").write_text("unset HISTFILE\n")
        env=dict(os.environ,HOME=tmp,ZDOTDIR=tmp,TERM="xterm-256color",PATH=tmp+":"+os.environ["PATH"],LUCY_TEST_MARK=mark)
        for key in ("TMUX","TMUX_PANE","LUCY_DASHBOARD","TERM_PROGRAM","HISTFILE"):
            env.pop(key,None)
        fd,slave=pty.openpty()
        proc=subprocess.Popen([sys.executable,lazy.__file__],env=env,stdin=slave,stdout=slave,stderr=slave)
        os.close(slave)
        return proc,fd

    def _until(self, fd, expected, wait=5):
        import os,select
        buf=b""
        deadline=time.monotonic()+wait
        while expected not in buf and time.monotonic()<deadline:
            if select.select([fd],[],[],.15)[0]:
                try:
                    buf+=os.read(fd,65536)
                except OSError:
                    break
        self.assertIn(expected,buf)
        return buf

    def _stop(self, proc, fd, mark):
        """Kill the relay and every process that inherited its mark (zsh in its own session, the helper flushing the
        journal at exit, a detached Machine refresh), bounded, so nothing writes the temp HOME while it is removed."""
        import os
        proc.kill()
        proc.wait()
        os.close(fd)
        self.assertTrue(reap_marked(mark),"descendants of the relay still running")

    @pytest.mark.slow
    @pytest.mark.real_tools("ps")
    def test_unfinished_command_stays_with_the_shell(self):
        """A line typed at zsh's continuation prompt (dquote> etc.) completes the shell
        command; it is never sent to Lazy as a question."""
        import os
        if not Path("/bin/zsh").exists() and not __import__("shutil").which("zsh"):
            self.skipTest("Requires zsh")
        with tempfile.TemporaryDirectory() as tmp:
            mark=os.urandom(8).hex()
            proc,fd=self._relay(tmp,mark)
            until=lambda expected:self._until(fd,expected)
            try:
                until(b"2004h")
                os.write(fd,b'echo "start\x1b\r')  # Alt-Enter: run as typed, like an approved draft.
                until(b"dquote>")
                os.write(fd,b"what happened here\r")
                self.assertIn(b"unclosed command",until(b"dquote>"))
                os.write(fd,b'end"\r')
                until(b"start\r\nwhat happened here\r\nend")  # The echo ran with all three lines.
                self.assertFalse((Path(tmp)/"called").exists())
            finally:
                self._stop(proc,fd,mark)

    @pytest.mark.slow
    @pytest.mark.real_tools("git","ps")
    def test_one_word_commands_run_natively(self):
        """A one-word line (ls, pwd, git) is classified by its whole first word, so it runs in the shell and is never
        sent to Lazy or a provider."""
        import os
        if not Path("/bin/zsh").exists():
            self.skipTest("Requires zsh")
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp)/"only-here.txt").write_text("x")
            mark=os.urandom(8).hex()
            proc,fd=self._relay(tmp,mark)
            try:
                self._until(fd,b"2004h")
                os.write(fd,b"cd "+tmp.encode()+b"\x1b\r")
                os.write(fd,b"ls\r")
                self._until(fd,b"only-here.txt")
                os.write(fd,b"pwd\r")
                self._until(fd,os.path.realpath(tmp).encode().split(b"/")[-1]+b"\r\n")
                os.write(fd,b"git\r")
                self._until(fd,b"usage: git")
                self.assertFalse((Path(tmp)/"called").exists())
            finally:
                self._stop(proc,fd,mark)

    def test_masking_never_changes_routing_or_the_command_run(self):
        """Masking is for stored, journaled and model-bound text only: lines that look like secrets route as typed
        (and run as typed: test_masking_never_changes_the_command_run, in the real shell)."""
        import lucytop.core.secrets as secrets
        import lucytop.plane.store as store
        from lucytop.lazy.route import decide
        lines=["echo the token is expired",'echo "the token is expired"',"export PASSWORD=x",'echo "P=$PASSWORD" my password is hunter2']
        self.assertTrue(all(store.mask_text(line)[0]!=line for line in lines))   # each one would be masked if stored
        routes=[decide(line,"builtin") for line in lines]
        def boom(*a,**k):
            raise AssertionError("routing must never mask")
        with patch.object(secrets,"clean",boom),patch.object(store,"mask_text",boom),patch.object(store,"mask",boom):
            self.assertEqual([decide(line,"builtin") for line in lines],routes)   # decided on the line as typed
        self.assertEqual([r[0] for r in routes[1:]],["run","run","run"])

    @pytest.mark.slow
    @pytest.mark.real_tools("ps")
    def test_masking_never_changes_the_command_run(self):
        """The run half of the test above: lines that look like secrets run exactly as typed in the real shell (the
        pty shows the unmasked output)."""
        import os
        if not Path("/bin/zsh").exists():
            self.skipTest("Requires zsh")
        with tempfile.TemporaryDirectory() as tmp:
            mark=os.urandom(8).hex()
            proc,fd=self._relay(tmp,mark)
            try:
                self._until(fd,b"2004h")
                os.write(fd,b'echo "the token is expired"\r')
                self._until(fd,b"\r\nthe token is expired\r\n")
                os.write(fd,b"export PASSWORD=x\r")
                os.write(fd,b'echo "P=$PASSWORD" my password is hunter2\r')
                self._until(fd,b"P=x my password is hunter2\r\n")
                self.assertFalse((Path(tmp)/"called").exists())
            finally:
                self._stop(proc,fd,mark)

    @pytest.mark.slow
    @pytest.mark.real_tools("zsh")
    def test_first_word_is_the_whole_word(self):
        import re,shutil,subprocess
        zsh=shutil.which("zsh")
        if not zsh:
            self.skipTest("Requires zsh")
        source=Path(lazy.__file__).with_name("terminal.zsh").read_text()
        expr=re.search(r'whence -w -- "(\$\{\$\{\([A-Za-z]+\)BUFFER\}\[1\]\})"',source).group(1)
        for line,first in [("ls","ls"),("pwd","pwd"),("git","git"),("ls -la","ls"),("what happened here","what"),
                           ("git status","git"),('echo "a b"',"echo")]:
            got=subprocess.run([zsh,"-fc",f'BUFFER=$1; print -r -- "{expr}"',"zsh",line],capture_output=True,text=True).stdout
            self.assertEqual(got,first+"\n",line)

    @pytest.mark.slow
    @pytest.mark.real_tools("zsh")
    def test_incomplete_draft_is_detected(self):
        import shutil,subprocess
        zsh=shutil.which("zsh")
        if not zsh:
            self.skipTest("Requires zsh")
        source=Path(lazy.__file__).with_name("terminal.zsh").read_text()
        func=source[source.index("_lazy_complete() {"):source.index("_lazy_accept() {")]
        for command,complete in [('cd "/tmp/x"',True),('cd "/tmp/x',False),("echo $(date",False),
                                 ("if true; then echo hi",False),("ls -la ~",True)]:
            rc=subprocess.run([zsh,"-fc",func+'\n_lazy_complete "$1"',"zsh",command]).returncode
            self.assertEqual(rc==0,complete,command)

    @pytest.mark.slow
    @pytest.mark.real_tools("seq", "zsh")
    def test_interactive_shell(self):
        import os,pty,select,subprocess,sys
        if not Path("/bin/zsh").exists():
            self.skipTest("Requires zsh")
        with tempfile.TemporaryDirectory() as tmp:
            fake=Path(tmp)/"claude"
            fake.write_text(f"""#!{sys.executable}
import json,sys
from pathlib import Path
root=Path({tmp!r})
data=json.load(sys.stdin)
if 'line' in data:
    assert 'terminal_results' not in data
    (root/'classified').write_text(data['line'])
    if data['line']=='why?':
        assert data['previous_turn']['reply']=='system ready'
        print('NO')
        sys.exit()
    print('YES extra' if 'unsafe' in data['line'] else 'NO' if data['line'] in ('go to Downloads','show my system','inspect a file') else 'YES')
else:
    (root/'called').touch()
    if data['request']=='inspect a file':
        print('PLAN Identify file')
        print('ASK '+json.dumps(dict(question='Which file?',context='Candidates in order: pwd, hosts.')))
        sys.exit()
    if data['request']=='pwd':
        assert data['clarification']['request']=='inspect a file'
        assert data['clarification']['context']=='Candidates in order: pwd, hosts.'
        assert data['clarification']['question']=='Which file?'
        assert data['clarification']['activity_log'] and data['activity_log']
        print('FINDING File identified' if data['scratchpad'] else 'PLAN Use clarification')
        print('NOTE File identified as pwd' if data['scratchpad'] else 'READY')
        sys.exit()
    if data['request']=='show my system':
        runs=data['terminal_results']
        assert len(runs)==6
        assert [r['output'].strip() for r in runs[:-1]]==['2','3','4','5','6']
        assert len(set(r['command'] for r in runs[:-1]))==1
        result=runs[-1]
        assert result['output'].endswith('150\\ndiagnostic error'),repr(result['output'][-120:])
        assert result['exit'].startswith('1 ')
        assert 'LOCAL' not in str(data)
    if data['request']=='go to Downloads':
        assert 'terminal_results' not in data
        assert not data['conversation']
    if data['request']=='why?':
        turn=data['conversation'][-1]
        assert turn['request']=='show my system' and turn['reply']=='system ready'
        assert turn['findings']==['Target supplied']
    if not data['scratchpad']:
        import time
        time.sleep(.2)
        print('PLAN Prepare command')
        print('READY')
    else:
        print('FINDING Target supplied')
        print('NOTE follow-up answered' if data['request']=='why?' else 'NOTE system ready' if data['request']=='show my system' else 'COMMAND touch '+str(root/'approved'))
""")
            fake.chmod(0o700)
            (Path(tmp)/".zshrc").write_text("unset HISTFILE\n")
            env=dict(os.environ,HOME=tmp,ZDOTDIR=tmp,TERM="xterm-256color",PATH=tmp+":"+os.environ["PATH"])
            # TERM_PROGRAM=Apple_Terminal makes /etc/zshrc pick its own HISTFILE.
            for key in ("TMUX","TMUX_PANE","LUCY_DASHBOARD","TERM_PROGRAM","HISTFILE"):
                env.pop(key,None)
            fd,slave=pty.openpty()
            proc=subprocess.Popen([sys.executable,lazy.__file__],env=env,stdin=slave,stdout=slave,stderr=slave)
            os.close(slave)
            def until(expected):
                buf=b""
                deadline=time.monotonic()+5
                while expected not in buf and time.monotonic()<deadline:
                    if select.select([fd],[],[],.15)[0]:
                        buf+=os.read(fd,65536)
                self.assertIn(expected,buf[-100000:])
                return buf
            try:
                until(b"2004h")
                for control in (b"lazy unknown-test",b"  lazy   unknown-test"):
                    os.write(fd,control+b"\r")
                    self.assertIn(b"Usage: lazy",until(b"2004h"))
                for control in (b"lazy optimize",b"optimize sage"):
                    os.write(fd,control+b"\r")
                    self.assertIn(b"No new eligible examples",until(b"2004h"))
                os.write(fd,b"lazy machine\r")
                self.assertIn(b"Machine reference saved",until(b"2004h"))
                self.assertTrue((Path(tmp)/"Library/Application Support/LucyTop/Lazy/Machine.md").exists())
                stub=Path(tmp)/"sudo"
                stub.write_text("#!/bin/sh\nexit 1\n")
                stub.chmod(0o700)
                os.write(fd,b"sudo lazy machine refresh\r")
                self.assertIn(b"Machine reference saved",until(b"2004h"))
                self.assertFalse((Path(tmp)/"classified").exists())
                for i in range(6):
                    os.write(fd,b"echo $((++lucy_test_count))\r")
                    until(b"2004h")
                os.write(fd,b"cd /tmp && seq 1 150; echo diagnostic error >&2; false\r")
                output=until(b"2004h")
                self.assertIn(b"149\r\n150",output)
                self.assertNotIn(b"\x1b[?1049h",output)
                self.assertFalse((Path(tmp)/"called").exists())
                record=Path(tmp)/"classified"
                # Plain commands are recognised locally: no Claude call at all.
                self.assertFalse(record.exists())
                for line,expected in [(b"lazy off",b"Lazy is off"),(b"lazy status",b"Lazy is off"),
                                      (b"echo LOCAL",b"LOCAL"),(b"lazy activate",b"Lazy is on")]:
                    os.write(fd,line+b"\r")
                    self.assertIn(expected,until(b"2004h"))
                self.assertFalse(record.exists())
                # An ambiguous destructive line goes to the classifier, which fails closed.
                Path("/tmp/lucy-unsafe-probe").unlink(missing_ok=True)
                os.write(fd,b"rm unsafe\r")
                self.assertIn(b"Context kept" if False else b"Nothing ran",until(b"Nothing ran"))
                for _ in range(100):
                    if record.exists() and record.read_text():
                        break
                    time.sleep(.05)
                self.assertEqual(record.read_text(),"rm unsafe")
                os.write(fd,b"\x15")  # Clear the retained line in this PTY.
                os.write(fd,b"show my system\r")
                progress=until(b"Planning next steps")
                os.write(fd,b"\x14")
                progress+=until(b"Advice")
                time.sleep(.45)  # Let the result arrive before finishing the note.
                os.write(fd,b"Use the cached version first\r")
                progress+=until(b"system ready")
                self.assertIn(b"Lazy \xc2\xb7",progress)  # routed locally, with the reason shown
                self.assertIn(b"Planning next steps",progress)
                self.assertIn(b"\r\x1b[2Ksystem ready",progress)
                os.write(fd,b"\x1b[A")
                until(b"show my system")
                history=Path(tmp)/".lucytop_history"
                restored=subprocess.check_output(["/bin/zsh","-fic",
                    'fc -R "$1"; fc -ln -1',"test",str(history)],env=env)
                self.assertIn(b"show my system",restored)
                os.write(fd,b"\x15why?\r")
                until(b"Planning next steps")
                os.write(fd,b"\x14")
                until(b"Advice")
                os.write(fd,b"discard this\x1b")
                until(b"follow-up answered")
                os.write(fd,b"\x07")
                until(b"conversation cleared")
                os.write(fd,b"go to Downloads\r\r")
                until(b"Review")
                time.sleep(.5)  # the shell settles into review: nothing observable to wait on
                self.assertTrue((Path(tmp)/"called").exists())
                self.assertFalse((Path(tmp)/"approved").exists())
                os.write(fd,b"\r")
                until(b"2004h")
                for _ in range(20):
                    if (Path(tmp)/"approved").exists():
                        break
                    time.sleep(.05)
                self.assertTrue((Path(tmp)/"approved").exists())
                os.write(fd,b"lazy timings\r")
                view=until(b"2004h")
                self.assertRegex(view,rb"Claude calls [23]")  # 3 if `go` is installed and the line is ambiguous
                self.assertIn(b"Approval wait",view)
                self.assertIn(b"Exit 0",view)
                os.write(fd,b"lazy comment good result\r")
                until(b"Saved feedback")
                os.write(fd,b"lazy timings summary\r")
                self.assertIn(b"Calls/req",until(b"2004h"))
                os.write(fd,b"lazy catalog advice\r")
                self.assertIn(b"Use the cached version first",until(b"2004h"))
                with patch.dict(os.environ,HOME=tmp),lazy.baseline.connect(catalog=True) as book:
                    items=book.execute("SELECT * FROM examples ORDER BY rowid").fetchall()
                    # Only requests to Lazy are catalogued; commands typed by the user are not.
                    self.assertEqual([i["ask"] for i in items],["show my system","why?","go to Downloads"])
                    self.assertNotIn("diagnostic error","".join(book.iterdump()))
                    self.assertIn("Plan",items[0]["steps"])
                    self.assertIn("system ready",items[0]["reply"])
                    self.assertEqual(book.execute("SELECT count(*) FROM advice").fetchone()[0],1)
                    note=book.execute("SELECT * FROM advice").fetchone()
                    self.assertEqual(note["id"],items[0]["id"])
                    self.assertEqual(note["stage"],"Planning next steps")
                    self.assertIn("approved",items[-1]["executed"])
                    self.assertNotIn("LOCAL","".join(book.iterdump()))
                with patch.dict(os.environ,HOME=tmp),lazy.baseline.connect() as db:
                    rows=db.execute("SELECT * FROM requests ORDER BY rowid").fetchall()
                    self.assertEqual([r["outcome"] for r in rows],["command"]*7+["failed","answer","answer","draft"])
                    self.assertEqual(sum(r["calls"] for r in rows[:7]),0)  # no classifier calls for commands
                    self.assertGreater(rows[-1]["review_ms"],300)
                    self.assertGreater(db.execute("SELECT duration_ms FROM stages WHERE stage='advice wait'").fetchone()[0],0)
                    self.assertEqual(rows[6]["exit_code"],1)
                    self.assertEqual(db.execute("SELECT comment FROM comments").fetchone()[0],"good result")
                    dump="".join(db.iterdump())
                    for private in ("diagnostic error","Downloads","show my system","LOCAL"):
                        self.assertNotIn(private,dump)
                os.write(fd,b"inspect a file\r")
                self.assertIn(b"Question: Which file?",until(b"Reply"))
                os.write(fd,b"pwd\r")
                until(b"File identified as pwd")
                # "inspect a file" was routed locally; the last classified line depends on whether `go` exists.
                self.assertIn(record.read_text(),("rm unsafe","go to Downloads"))
            finally:
                os.write(fd,b"\x03exit\r")
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    proc.wait(timeout=2)
                os.close(fd)

class DiagnosticTests(unittest.TestCase):
    def test_log_first_then_local_check(self):
        with tempfile.TemporaryDirectory() as temp,patch("lucytop.lazy.terminal.context",return_value={}), \
                patch.object(lazy.lucy_config,"claude_cli",return_value=str(Path(temp)/"simulator")):
            folder=Path(temp)
            lazy.event(folder,"Local","private-local-argument")
            lazy.event(folder,"Exit","1  0s")
            cli=folder/"simulator"
            cli.write_text("""#!/usr/bin/env python3
import json,sys
facts=json.load(sys.stdin)
assert list(facts)[0]=="activity_log"
assert "private-local-argument" not in str(facts)
assert "Exit" in str(facts["activity_log"])
if "results" not in facts:
    print("PLAN Verify OS and memory")
    print("CHECK system")
else:
    assert "ProductVersion" in facts["results"]["system"]
    assert facts["scratchpad"][0]["checks"]==["system"]
    if "memory" not in facts["results"]:
        print("FINDING System version verified")
        print("CHECK memory")
    elif "feedback" not in facts:
        print("python -c 'print(1)'")
    else:
        assert len(facts["scratchpad"])==2
        print("FINDING Memory check completed")
        assert facts["terminal_columns"]>0
        print("NOTE System version verified")
        print()
        print("Check     Status")
        print("Memory    Complete")
""")
            cli.chmod(0o700)
            s=lazy.Session(folder)
            s.ask("what version is this Mac running?",force=True)
            for _ in range(250):
                if s.mode!="Thinking":
                    break
                s.review()
                time.sleep(.01)
            self.assertEqual(s.last,"NOTE System version verified\n\nCheck     Status\nMemory    Complete")
            self.assertEqual(s.mode,"Ask")
            self.assertIsNone(s.shell)
            self.assertEqual(s.rounds,2)
            self.assertEqual(s.retries,1)
            log=(folder/"activity.log").read_text()
            self.assertLess(log.index("Plan  Verify"),log.index("Check  system"))
            self.assertIn("Finding  System version verified",log)
            self.assertIn("ProductVersion",log)
            s.close()

    def test_unknown_check_never_executes(self):
        with patch.object(lazy.sp,"run") as run:
            for value in ("files;echo", "pid:123;ls","port:99999","rm","$(pwd)"):
                with self.assertRaises(ValueError):
                    lazy.inspect_local(value,"/tmp")
            run.assert_not_called()

    def test_clear_context(self):
        with tempfile.TemporaryDirectory() as temp:
            folder=Path(temp)
            lazy.event(folder,"Approved","echo earlier")
            lazy.event(folder,"Clear","Reset")
            lazy.event(folder,"Ask","current")
            self.assertEqual(len(lazy.recent_log(folder)),1)


class SecretFilterTests(unittest.TestCase):
    SECRETS={
        "GITHUB_TOKEN=ghx1234567":"ghx1234567",
        "export AWS_SECRET_ACCESS_KEY=wJalrXUtnFEMI/K7MDENG/bPxRfiCY":"wJalrXUtnFEMI",
        "DB_PASSWORD=hunter2":"hunter2",
        "db.password = hunter2":"hunter2",
        '{"token": "abc123def"}':"abc123def",
        "'api_key': 'k-998877'":"k-998877",
        "client_secret: s3cr3tvalue":"s3cr3tvalue",
        "Authorization: Bearer eyJhbGciOi.payload.sig":"eyJhbGciOi",
        "curl -H 'Authorization: Basic dXNlcjpwYXNz'":"dXNlcjpwYXNz",
        "password hunter2":"hunter2",
        "--password=hunter2":"hunter2",
        "key AKIAIOSFODNN7EXAMPLE":"AKIAIOSFODNN7EXAMPLE",
        "gho_abcdefghijklmnop":"abcdefghijklmnop",
        "slack xoxb-1234-5678-abcdefgh":"abcdefgh",
        "jwt eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.c2lnbmF0dXJl":"c2lnbmF0dXJl",
        "git clone https://user:p4ssw0rd@github.com/x/y":"p4ssw0rd",
        "postgres://admin:hunter2@db:5432/app":"hunter2",
        "sk-ant-api03-abcdefghijkl":"abcdefghijkl",
    }

    def test_secrets_are_redacted(self):
        for text,secret in self.SECRETS.items():
            with self.subTest(text=text):
                cleaned=lazy.clean(text)
                self.assertNotIn(secret,cleaned)
                self.assertIn("[redacted]",cleaned)

    def test_variable_name_is_kept(self):
        self.assertEqual(lazy.clean("GITHUB_TOKEN=abc123"),"GITHUB_TOKEN=[redacted]")
        self.assertEqual(lazy.clean('{"token": "abc"}'),'{"token": "[redacted]"}')

    def test_ordinary_text_is_untouched(self):
        for text in ("tokens used: 1500","ls -la ~/.ssh","git push origin main",
                     "Docker listening on 127.0.0.1:5432","the secret sauce is tests",
                     "https://github.com/x/y","PID 123 tokenizer.py running"):
            with self.subTest(text=text):
                self.assertEqual(lazy.clean(text),text)

    def test_redaction_is_idempotent(self):
        for text in self.SECRETS:
            with self.subTest(text=text):
                once=lazy.clean(text)
                self.assertEqual(lazy.clean(once),once)

    @pytest.mark.slow
    @pytest.mark.serial
    def test_long_lines_stay_fast(self):
        start=time.perf_counter()
        for text in ("a"*9000,"a."*4500,"a:"*4500,"x=-"*3000):
            lazy.clean(text)
        self.assertLess(time.perf_counter()-start,0.1)


# Every Lazy model call goes through the gateway (lucy_llm): answers with Call.poll(), classify with call().
import json
import os
import subprocess

import pytest

import lucytop.llm.gateway as lucy_llm


def _result(text="", outcome="ok", error=""):
    return lucy_llm.Result(text, {"in_bytes": 1, "out_bytes": len(text.encode()), "truncated": False}, "claude", None, 5, outcome, error)


class FakeCall:
    def __init__(self, result):
        self.result, self.cancelled = result, False

    def poll(self):
        return self.result

    def wait(self, timeout):
        return self.result

    def cancel(self):
        self.cancelled = True


def _answer(s, limit=300):
    for _ in range(limit):
        if s.mode != "Thinking":
            return
        s.review()
        time.sleep(.01)
    raise AssertionError("Lazy did not finish")


@pytest.fixture
def session(tmp_path, monkeypatch, no_cli):
    monkeypatch.setattr(lazy, "context", lambda: {})
    s = lazy.Session(tmp_path)
    yield s
    s.close()


def test_lazy_answer_via_gateway(session, monkeypatch, tmp_path):
    seen = []

    def start(*a, **k):
        seen.append((a, k))
        return FakeCall(_result("PLAN Read the OS version\nASK Which Mac?"))
    monkeypatch.setattr(lucy_llm, "start", start)
    monkeypatch.delenv("LAZY_MODEL", raising=False)
    session.ask("what version is this Mac running?", force=True)
    _answer(session)
    assert session.last == "ASK Which Mac?" and session.mode == "Ask"
    (name, prompt, payload), k = seen[0]
    assert (name, prompt) == ("lazy_answer", lazy.PROMPT)
    assert json.loads(payload)["request"] == "what version is this Mac running?"
    assert k == {"model": None, "cwd": tmp_path, "source": "lazy", "task": session.trace.rid, "timeout": lazy.TOTAL_LIMIT}
    assert [s[0] for s in session.trace.steps].count("claude") == 1


def test_lazy_unavailable_message(session, no_cli):
    session.ask("what version is this Mac running?", force=True)
    _answer(session)
    assert session.mode == "Ask" and session.last == ""
    line = [e for e in session.events if "  Claude  " in e][-1]
    assert "Claude  claude" in line and "claude CLI not found" in line


def test_lazy_env_model_override(session, monkeypatch):
    seen = []
    monkeypatch.setattr(lucy_llm, "start", lambda *a, **k: seen.append(k) or FakeCall(_result("PLAN x\nASK y?")))
    monkeypatch.setenv("LAZY_MODEL", "opus")
    session.ask("explain the load", force=True)
    _answer(session)
    assert seen[0]["model"] == "opus"


def test_lazy_failed_call_logs_the_error(session, monkeypatch):
    monkeypatch.setattr(lucy_llm, "start", lambda *a, **k: FakeCall(_result(outcome="failed", error="Not logged in")))
    session.ask("explain the load", force=True)
    _answer(session)
    assert session.last == "" and session.mode == "Ask"
    assert any("Claude  Not logged in" in e for e in list(session.events)[-2:])
    assert "Pane is dead" not in "".join(session.events) and "Traceback" not in "".join(session.events)


def test_lazy_retry_cancels_the_slow_call_and_asks_again(session, monkeypatch):
    calls = []

    def start(*a, **k):
        calls.append(FakeCall(None if not calls else _result("PLAN x\nASK again?")))
        return calls[-1]
    monkeypatch.setattr(lucy_llm, "start", start)
    monkeypatch.setattr(lazy, "CALL_LIMIT", 0)
    session.ask("explain the load", force=True)
    _answer(session)
    assert len(calls) == 2 and calls[0].cancelled and session.last == "ASK again?"
    assert any("Retry" in e for e in session.events)


@pytest.mark.slow
@pytest.mark.serial
def test_lazy_cancel_stops_the_provider_process(tmp_path, monkeypatch, slow_cli):
    monkeypatch.setattr(lazy, "context", lambda: {})
    session = lazy.Session(tmp_path)
    session.ask("explain the load", force=True)
    for _ in range(300):
        if slow_cli.pids.exists() and slow_cli.pids.read_text().strip():
            break
        time.sleep(.01)
    pids = [int(p) for p in slow_cli.pids.read_text().split()]
    began = time.monotonic()
    session.cancel()
    assert time.monotonic()-began < 1 and session.mode == "Ask" and session.child is None
    for _ in range(200):
        alive = []
        for pid in pids:
            try:
                os.kill(pid, 0)
                alive.append(pid)
            except ProcessLookupError:
                pass
        if not alive:
            break
        time.sleep(.01)
    assert not alive
    assert "Cancelled  Thinking" in session.events[-1]
    session.close()


@pytest.mark.parametrize("outcome,error", [("failed", subprocess.CalledProcessError), ("timeout", subprocess.TimeoutExpired),
                                           ("unavailable", OSError), ("refused", OSError), ("cancelled", OSError)])
def test_classify_errors_map(monkeypatch, tmp_path, outcome, error, no_cli):
    monkeypatch.setattr(lucy_llm, "call", lambda *a, **k: _result(outcome=outcome, error="why"))
    with pytest.raises(error):
        lazy.classify("ls foo", tmp_path, [], lazy.baseline.Trace())


def test_classify_via_gateway(monkeypatch, tmp_path, no_cli):
    seen = []
    monkeypatch.setattr(lucy_llm, "call", lambda *a, **k: seen.append((a, k)) or _result("YES\n"))
    monkeypatch.setenv("LAZY_CLASSIFY_MODEL", "sonnet")
    trace = lazy.baseline.Trace()
    assert lazy.classify("ls foo", tmp_path, [{"request": "a"}], trace) == "YES"
    (name, prompt, payload), k = seen[0]
    assert (name, prompt, json.loads(payload)) == ("lazy_classify", lazy.INTENT, {"line": "ls foo", "previous_turn": {"request": "a"}})
    assert k == {"model": "sonnet", "cwd": tmp_path, "source": "lazy", "task": trace.rid}
    monkeypatch.setattr(lucy_llm, "call", lambda *a, **k: _result("maybe"))
    with pytest.raises(ValueError):
        lazy.classify("ls foo", tmp_path, [], lazy.baseline.Trace())


def test_classify_payload_fits_its_cap():
    """The largest previous turn the helper keeps (request 1500 and reply 6000 characters, a PATH_MAX cwd, one 350-char
    finding per `limits.rounds` round), in astral characters (12 bytes each once classify's json.dumps escapes them),
    plus a 4096-character typed line, stays under lazy_classify's max_in_bytes."""
    wide = "\U0001F600"
    turn = {"request": wide*1500, "kind": "answer", "reply": wide*6000, "cwd": wide*256, "time": time.time(),
            "findings": [wide*350]*int(lazy.lucy_config.get("limits.rounds"))}
    encoded = json.dumps({"line": wide*4096, "previous_turn": turn})
    n = len(encoded.encode())+len(lazy.INTENT.encode())
    assert n <= lucy_llm.profile("lazy_classify")["max_in_bytes"], n


# The journal (the record) beside the catalog trace: one Lazy request is one episode.
import io
import sqlite3
import sys
import threading

import lucytop.plane.journal as lucy_journal
import lucytop.plane.store as lucy_store
import lucytop.lazy.baseline as baseline


def _rows(*sql_args):
    lucy_journal.flush(3)
    with lucy_store.connect() as db:
        return db.execute("SELECT source, kind, episode, text FROM journal ORDER BY id").fetchall()


def _draft(monkeypatch, tmp_path, replies, request="list the files here"):
    monkeypatch.setenv("LUCY_SESSION", str(tmp_path))
    monkeypatch.setattr(lazy, "context", lambda: {})
    monkeypatch.setattr(sys, "stdin", io.StringIO(request+"\n"))
    queue = list(replies)
    monkeypatch.setattr(lucy_llm, "start", lambda *a, **k: FakeCall(_result(queue.pop(0))))
    return lazy.helper(["--draft"])


def test_lazy_request_is_one_episode(tmp_path, monkeypatch, no_cli):
    recorder = baseline.Recorder(tmp_path)
    recorder.mark("S")
    code = _draft(monkeypatch, tmp_path, ["PLAN Look at the folder\nREADY", "FINDING Listing is simple\nCOMMAND ls"])
    assert code == 0
    # the relay's marks use the rid the helper published
    recorder.mark("D")
    assert recorder.active and recorder.active[1] == "draft"
    (tmp_path/"running.json").write_text(json.dumps({"command": "ls"}))
    (tmp_path/"exit-code").write_text("0")
    recorder.mark("B")
    recorder.mark("E", excerpt="a.txt\nb.txt")
    rows = _rows()
    assert [r["kind"] for r in rows] == ["request", "finding", "finding", "reply", "approval", "command", "output"]
    assert {r["source"] for r in rows} == {"lazy"} and len({r["episode"] for r in rows}) == 1
    assert rows[0]["text"] == "list the files here" and rows[3]["text"] == "draft: ls"
    assert rows[4]["text"] == "approved: ls" and rows[5]["text"] == "ls → exit 0" and rows[6]["text"] == "a.txt\nb.txt"
    with lucy_store.connect() as db:
        assert db.execute("SELECT ended FROM episodes WHERE id=?", (rows[0]["episode"],)).fetchone()[0] is not None


def test_lazy_note_outcome_ends_the_episode(tmp_path, monkeypatch, no_cli):
    _draft(monkeypatch, tmp_path, ["PLAN Look\nREADY", "FINDING Done\nNOTE It is fine"])
    rows = _rows()
    assert rows[-1]["kind"] == "reply" and rows[-1]["text"].startswith("answer:")
    with lucy_store.connect() as db:
        assert db.execute("SELECT ended FROM episodes WHERE id=?", (rows[0]["episode"],)).fetchone()[0] is not None


def test_native_command_journaled_with_exit(tmp_path):
    recorder = baseline.Recorder(tmp_path)
    recorder.mark("S")
    (tmp_path/"metrics.json").write_text(json.dumps(["command", [], 0, None, "rid-native", []]))
    recorder.mark("D")
    (tmp_path/"running.json").write_text(json.dumps({"command": "git status"}))
    (tmp_path/"exit-code").write_text("3")
    recorder.mark("B")
    recorder.mark("E", excerpt="fatal: not a repo")
    rows = _rows()
    assert [(r["kind"], r["text"]) for r in rows] == [("command", "git status → exit 3"), ("output", "fatal: not a repo")]
    assert rows[0]["episode"] == rows[1]["episode"] and "rid-native" in rows[0]["episode"]
    with lucy_store.connect() as db:
        assert db.execute("SELECT ended FROM episodes WHERE id=?", (rows[0]["episode"],)).fetchone()[0] is not None


def test_catalog_still_written(tmp_path, monkeypatch, no_cli):
    _draft(monkeypatch, tmp_path, ["PLAN Look\nREADY", "FINDING Done\nCOMMAND ls"])
    with baseline.connect(catalog=True) as db:
        row = db.execute("SELECT ask, status FROM examples").fetchone()
    assert row["ask"] == "list the files here" and row["status"] == "draft"


@pytest.mark.slow
@pytest.mark.serial
def test_relay_mark_never_blocks(tmp_path, monkeypatch):
    recorder = baseline.Recorder(tmp_path)
    recorder.mark("S")
    (tmp_path/"metrics.json").write_text(json.dumps(["command", [], 0, None, "rid-lock", []]))
    recorder.mark("D")
    (tmp_path/"running.json").write_text(json.dumps({"command": "sleep 1"}))
    (tmp_path/"exit-code").write_text("0")
    recorder.mark("B")
    with lucy_store.connect():
        pass
    blocker = sqlite3.connect(lucy_store.path(), timeout=1, isolation_level=None)
    blocker.execute("BEGIN EXCLUSIVE")
    try:
        start = time.perf_counter()
        recorder.mark("E", excerpt="x")
        assert time.perf_counter()-start < .05
    finally:
        blocker.execute("ROLLBACK")
        blocker.close()
    assert len(_rows()) == 2


def test_lazy_switch_off(tmp_path, monkeypatch, no_cli, settings):
    settings(**{"journal.sources.lazy": False})
    _draft(monkeypatch, tmp_path, ["PLAN Look\nREADY", "FINDING Done\nCOMMAND ls"])
    assert _rows() == []
    with baseline.connect(catalog=True) as db:
        assert db.execute("SELECT count(*) FROM examples").fetchone()[0] == 1


# The journal holds Lazy to the catalog's own sensitivity rule: what the catalog blanks is stored as the omit marker.
import lucytop.lazy.catalog as lazy_catalog

SENSITIVE_LINES = ["my token is abc123def456", "the secret is swordfish", "cat ~/.ssh/id_rsa"]


def _assert_omitted(secret, rows, kinds):
    got = {r["kind"]: r["text"] for r in rows}
    for kind in kinds:
        assert got[kind] == lazy_catalog.OMIT, (kind, got)
    assert all(secret not in r["text"] for r in rows)


@pytest.mark.parametrize("line", SENSITIVE_LINES)
def test_journal_omits_sensitive_request_and_reply(line, tmp_path, monkeypatch, no_cli):
    lazy_catalog.start("rid-sens", "s", line)
    lazy_catalog.complete("rid-sens", "answer", [], "all done")
    rows = _rows()
    assert rows[0]["text"] == lazy_catalog.OMIT and rows[1]["kind"] == "reply" and rows[1]["text"] == lazy_catalog.OMIT


@pytest.mark.parametrize("line", SENSITIVE_LINES)
def test_journal_omits_sensitive_check(line, tmp_path, monkeypatch, no_cli):
    monkeypatch.setattr(lazy, "context", lambda: {})
    s = lazy.Session(tmp_path)
    try:
        s.log("Check", line)
        s.log("Result", line)
    finally:
        s.close()
    rows = _rows()
    assert [r["kind"] for r in rows] == ["command", "output"] and all(r["text"] == lazy_catalog.OMIT for r in rows)


@pytest.mark.parametrize("line", SENSITIVE_LINES)
def test_journal_omits_sensitive_command_and_output(line, tmp_path):
    for command, excerpt in ((line, "fine"), ("ls", line)):
        recorder = baseline.Recorder(tmp_path)
        recorder.mark("S")
        (tmp_path/"metrics.json").write_text(json.dumps(["command", [], 0, None, "rid-"+str(len(command)), []]))
        recorder.mark("D")
        (tmp_path/"running.json").write_text(json.dumps({"command": command}))
        (tmp_path/"exit-code").write_text("0")
        recorder.mark("B")
        recorder.mark("E", excerpt=excerpt)
        rows = [r for r in _rows() if f"|rid-{len(command)}|" in r["episode"]]
        assert [r["kind"] for r in rows] == ["command", "output"]
        assert rows[0]["text"] == (lazy_catalog.OMIT if command == line else "ls → exit 0")
        assert rows[1]["text"] == lazy_catalog.OMIT
        assert not any(w in r["text"] for r in rows for w in ("abc123def456", "swordfish", "id_rsa"))


def test_journal_writer_never_recreates_a_gone_folder(tmp_path, monkeypatch, capsys):
    folder = tmp_path/"data"
    folder.mkdir(mode=0o700)
    monkeypatch.setattr(lucy_store, "path", lambda: folder/"state.sqlite3")
    with lucy_store.connect():
        pass
    import shutil
    with lucy_journal._cv:   # the writer cannot take the entry until the folder is gone
        lucy_journal.record("lazy", "request", "hello")
        shutil.rmtree(folder)
    lucy_journal.flush(3)
    assert not folder.exists()
    assert capsys.readouterr().err == ""
    assert lucy_journal._dropped.get(folder/"state.sqlite3", [0])[0] == 1


def test_lazy_model_calls_join_the_request_episode(tmp_path, monkeypatch, fake_cli):
    """Through the real gateway and a fake claude: classify, plan and answer rows share the request's one episode."""
    import lucytop.lazy.route as lazy_route
    n = tmp_path/"calls"
    fake_cli.claude(f'cat > /dev/null\nc=$(cat "{n}" 2>/dev/null || echo 0)\necho $((c+1)) > "{n}"\n'
                    'case $c in 0) echo NO;; 1) printf "PLAN Look\\nREADY\\n";; *) printf "FINDING Done\\nNOTE It is fine\\n";; esac')
    monkeypatch.setattr(lazy_route, "decide", lambda *a: ("classify", "unsure"))
    monkeypatch.setenv("LUCY_SESSION", str(tmp_path))
    monkeypatch.setattr(lazy, "context", lambda: {})
    monkeypatch.setattr(sys, "stdin", io.StringIO("what is going on here\n"))
    lazy.helper(["--draft"])
    rows = _rows()
    llm = [r for r in rows if r["text"].startswith("llm ")]
    assert any(r["text"].startswith("llm lazy_classify ") for r in llm) and any(r["text"].startswith("llm lazy_answer ") for r in llm)
    episodes = {r["episode"] for r in rows if r["source"] == "lazy"}
    assert len(episodes) == 1 and next(iter(episodes)).startswith("lazy|") and not next(iter(episodes)).startswith("lazy||")
    episode = next(iter(episodes))
    with lucy_store.connect() as db:
        assert db.execute("SELECT ended FROM episodes WHERE id=?", (episode,)).fetchone()[0] is not None
        ended = [json.loads(r[0]) for r in db.execute("SELECT payload FROM events WHERE topic='episode.ended'")]
        assert not db.execute("SELECT count(*) FROM episodes WHERE id LIKE 'lazy||%'").fetchone()[0]
    assert [e["entries"] for e in ended if e["id"] == episode] == [len(rows)]


def test_episode_key_masked():
    secret = "sk-ant-api03-"+"A"*40
    with lucy_store.connect() as db:
        with db:
            lucy_journal.record_now(db, "lazy", "request", "x", key=secret)
        ident = db.execute("SELECT id FROM episodes").fetchone()[0]
    assert "A"*40 not in ident and ident.startswith("lazy|")
