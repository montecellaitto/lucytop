import unittest
from unittest.mock import patch
from pathlib import Path
import tempfile
import time
import lucytop.lazy.terminal as lazy


class LazyTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.folder=Path(temp.name)
        self.s=lazy.Session(temp.name)
        self.addCleanup(temp.cleanup)
        self.addCleanup(self.s.close)
        self.context=patch("lucytop.lazy.terminal.context",return_value={}).start()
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
        self.s.ask("move to downloads",str(cli))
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
            self.s.ask(command,cli="/never/call/claude")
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
        self.s.ask("mypwd",cli="/never/call/claude")
        self.assertEqual(self.s.mode,"Review")
        self.s.execute(self.s.last)
        self.wait()
        self.assertTrue(self.s.history[-1]["local"])
        self.assertEqual(list(self.s.output),[self.s.cwd])

class NativeTerminalTests(unittest.TestCase):
    def test_output_excerpt(self):
        self.assertEqual(lazy.output_excerpt(b"\x1b[31merror\x1b[0m\r\ntoken=abc"),"error\ntoken=[redacted]")
        self.assertNotIn("hidden",lazy.output_excerpt(b"\x1b[?1049hhidden"))
        excerpt=lazy.output_excerpt(b"start"+b"x"*9000+b"end")
        self.assertTrue(excerpt.endswith("end"))
        self.assertNotIn("start",excerpt)

    def test_unfinished_command_stays_with_the_shell(self):
        """A line typed at zsh's continuation prompt (dquote> etc.) completes the shell
        command; it is never sent to Lazy as a question."""
        import os,pty,select,subprocess,sys
        if not Path("/bin/zsh").exists() and not __import__("shutil").which("zsh"):
            self.skipTest("Requires zsh")
        with tempfile.TemporaryDirectory() as tmp:
            fake=Path(tmp)/"claude"
            fake.write_text(f"#!{sys.executable}\nfrom pathlib import Path\nPath({tmp!r},'called').touch()\nprint('NO')\n")
            fake.chmod(0o700)
            (Path(tmp)/".zshrc").write_text("unset HISTFILE\n")
            env=dict(os.environ,HOME=tmp,ZDOTDIR=tmp,TERM="xterm-256color",PATH=tmp+":"+os.environ["PATH"])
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
                self.assertIn(expected,buf)
                return buf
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
                proc.kill()
                proc.wait()
                os.close(fd)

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
                time.sleep(.1)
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
                time.sleep(.5)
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
        with tempfile.TemporaryDirectory() as temp,patch("lucytop.lazy.terminal.context",return_value={}):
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
            s.ask("what version is this Mac running?",str(cli),force=True)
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

    def test_long_lines_stay_fast(self):
        start=time.perf_counter()
        for text in ("a"*9000,"a."*4500,"a:"*4500,"x=-"*3000):
            lazy.clean(text)
        self.assertLess(time.perf_counter()-start,0.1)
