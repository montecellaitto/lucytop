import pytest
import curses
import unittest
from lucytop.ui.explorer import Index
import lucytop.ui.overview as ui


class GraphTests(unittest.TestCase):
    def test_round_trip(self):
        idx=Index()
        idx.processes("42 1 alice S 2.0 3.0 01:20 /Applications/My App.app/Contents/MacOS/My App")
        idx.applications([dict(name="My App",pid="42",path="/Applications/My App.app",state="Front",exe="/bin/app",version="1",id="example.app")])
        idx.sockets("p42\ncMy App\nf3\nPTCP\nn*:5432\nTST=LISTEN\nf4\nPTCP\nn127.0.0.1:5432->127.0.0.1:45678\nTST=ESTABLISHED")
        idx.services("42 0 example.server","user")
        idx.files("p42\nfcwd\nn/tmp\nftxt\nn/usr/lib/example.dylib")
        pid=("pid","42")
        for query in ("port:5432","app:My App","service:example.server","user:alice","dep:example.dylib","connection:45678"):
            target=idx.search(query)[0]
            self.assertIn(target,idx.links[pid])
            self.assertIn(pid,idx.links[target])
        self.assertEqual(idx.links[("port","TCP/5432")][pid],"Listener")
        self.assertFalse(idx.search("port:45678"))
        self.assertEqual(idx.nodes[pid]["Working directory"],"/tmp")

    def test_wrap(self):
        text="/Applications/Example.app/Contents/MacOS/Example"
        self.assertEqual("".join(v for k,v in ui.wrapped_rows([("Location",text)],15)),text)

    def test_unbound_udp(self):
        idx=Index()
        idx.sockets("p99\nf1\nPUDP\nn*:*\nf2\nPUDP\nn*:5353")
        self.assertEqual(idx.search("port:"),[("port","UDP/5353")])

class LineageTests(unittest.TestCase):
    def test_branch_and_sections(self):
        from lucytop.ui.explorer import family,ancestors,detail_groups
        idx=Index()
        idx.processes("1 0 root S 0 0 1 launchd\n10 1 alice S 1 2 1 /Applications/X.app/Contents/MacOS/X\n11 10 alice R 2 3 1 worker\n12 11 alice S 1 1 1 leaf")
        idx.sockets("p11\nf8\nPTCP\nn*:8080\nTST=LISTEN")
        root=("pid","10")
        child=("pid","11")
        self.assertEqual(ancestors(idx,child),[("pid","1"),root])
        self.assertEqual([k for _,k in family(idx,root,{root})],[root,child])
        self.assertEqual(len(list(family(idx,root,{root,child}))),3)
        groups=dict(detail_groups(idx,child))
        self.assertIn("Local ports",groups)
        self.assertIn("Resource use",groups)
        self.assertNotIn("Mapped libraries",groups)
        self.assertTrue(all(v for v in groups.values()))

    def test_cyclic_or_partial_data(self):
        from lucytop.ui.explorer import family,ancestors
        idx=Index()
        idx.processes("1 2 root S 0 0 1 a\n2 1 root S 0 0 1 b")
        root=("pid","1")
        self.assertEqual(len(ancestors(idx,root)),1)
        self.assertEqual(len(list(family(idx,("pid","2"),set(idx.nodes)))),2)

    def test_framework_resources_are_not_libraries(self):
        idx=Index()
        idx.files("p42\nftxt\nn/A/Foo.framework/Versions/A/Foo\nftxt\nn/A/Foo.framework/Resources/messages.loctable")
        self.assertEqual(idx.search("dep:"),[("dep","/A/Foo.framework/Versions/A/Foo")])

class StateTests(unittest.TestCase):
    def test_summary_fits_without_partial_numbers(self):
        from lucytop.ui.explorer import status_line
        idx=Index()
        idx.processes("42 1 alice S+ 2.1 3.0 01:20 worker")
        self.assertEqual(status_line(idx,("pid","42"),15),"Sleeping")
        self.assertEqual(status_line(idx,("pid","42"),52),"Sleeping   CPU 2.1%   RAM 3.0%   up 01:20   alice")

    def test_binding_and_past_exit(self):
        from lucytop.ui.explorer import status_line
        idx=Index()
        idx.sockets("p42\nf3\nPTCP\nn127.0.0.1:5432\nTST=LISTEN")
        self.assertEqual(status_line(idx,("port","TCP/5432"),80),"Listening   1 process   1 socket   Loopback only")
        idx.services("42 1 demo","user")
        self.assertEqual(status_line(idx,("service","user/demo"),80),"Running   user job   PID 42   Last status 1")


class StoreBackedTests(unittest.TestCase):
    """Task 11: the explorer index is collected on demand; the explorer and --inspect read the store."""
    PS="  1     0 root     Ss   0.0  0.1 01:00:00 /sbin/launchd\n 42     1 alice    S    2.0  3.0    01:20 /Applications/My App.app/Contents/MacOS/My App"
    SOCKETS="p42\ncMy App\nu501\nf3\nPTCP\nn*:5432\nTST=LISTEN\nf4\nPTCP\nn127.0.0.1:5432->127.0.0.1:45678\nTST=ESTABLISHED"
    FILES="p42\nfcwd\nn/tmp\nftxt\nn/usr/lib/example.dylib"
    USER="PID\tStatus\tLabel\n42\t0\texample.server\n-\t1\texample.idle"
    SYSTEM="system = {\n\tservices = {\n\t\t1     0 \tcom.example.boot\n\t}\n}"
    APPS=[dict(name="My App",pid="42",path="/Applications/My App.app",state="Front",exe="/bin/app",version="1",id="example.app")]

    def setUp(self):
        import os,tempfile
        from unittest.mock import patch
        import lucytop.plane.store as store
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for p in (patch.dict(os.environ,HOME=tmp.name),patch.object(store,"local_host",lambda:"exphost")):
            p.start()
            self.addCleanup(p.stop)

    def fake(self,*args,timeout=5,**kw):
        return {"ps":self.PS,"launchctl":self.USER if args[1]=="list" else self.SYSTEM}.get(args[0]) or \
               (self.SOCKETS if "-iTCP" in args else self.FILES)

    def commands(self):
        from unittest.mock import patch
        import lucytop.jobs.metrics as m
        return patch.object(m,"command",self.fake),patch.object(m,"app_inventory",lambda:list(self.APPS))

    def raising(self):
        from unittest.mock import patch
        import lucytop.jobs.metrics as m
        def boom(*a,**k):
            raise AssertionError("the explorer ran a command itself")
        return patch.object(m,"command",boom),patch.object(m,"app_inventory",boom)

    def seed(self,at=None):
        import time
        import lucytop.ui.explorer as ex,lucytop.plane.store as store
        a,b=self.commands()
        with a,b:
            rows=ex.explorer_index()
        with store.connect() as db:
            store.write(db,"exphost","explorer_index",rows,5,kind="metric")
            if at is not None:
                db.execute("UPDATE latest SET collected_at=? WHERE job='explorer_index'",(at,))
                db.commit()
        return rows

    def test_index_job_records_raw(self):
        import lucytop.ui.explorer as ex,lucytop.jobs.metrics as m,lucytop.plane.store as store,lucytop.core.config as lucy_config,lucytop.plane.collector as lucy_collector
        a,b=self.commands()
        with a,b:
            out=ex.explorer_index()
        self.assertIsInstance(out,store.Records)
        rows=dict(out)
        self.assertEqual(rows["processes"],"2 lines")
        self.assertEqual(rows["sockets"],f"{len(self.SOCKETS.splitlines())} lines")
        self.assertEqual(set(rows),{"processes","sockets","files","user jobs","system jobs","apps"})
        self.assertEqual("\n".join(out.records["processes"]),self.PS)
        with patch_command_error():
            self.assertTrue(dict(ex.explorer_index())["processes"].startswith("Error: "))
        self.assertEqual(m.JOBS[ex.explorer_index],5)
        self.assertIn("explorer_index",lucy_config.get("collector.on_demand"))
        self.assertIn("explorer_index",lucy_collector.default_jobs())
        # Not a state job: two different readings write latest only (no history, changes or state events).
        with a,b:
            lucy_collector.collect_once(["explorer_index"],"exphost")
        self.PS+="\n 43     1 alice    S    0.0  0.1    00:01 /bin/other"
        with self.commands()[0],self.commands()[1]:
            lucy_collector.collect_once(["explorer_index"],"exphost")
        with store.connect() as db:
            got=store.read(db,"exphost",["explorer_index"])["explorer_index"]
            self.assertEqual(dict(got.rows)["processes"],"3 lines")
            for table in ("history","changes"):
                self.assertEqual(db.execute(f"SELECT COUNT(*) FROM {table} WHERE job='explorer_index'").fetchone()[0],0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM events WHERE topic LIKE 'state.changed.explorer_index%'").fetchone()[0],0)

    def test_build_from_matches_build(self):
        import lucytop.ui.explorer as ex,lucytop.plane.store as store
        old=Index()  # today's parser, fed the same text the commands print
        old.processes(self.PS)
        old.sockets(self.SOCKETS)
        old.files(self.FILES)
        old.services(self.USER,"user")
        old.services("\t\t1     0 \tcom.example.boot\n","system")
        old.applications(self.APPS)
        rows=self.seed()
        with store.connect() as db:
            back=store.read(db,"exphost",["explorer_index"])["explorer_index"].rows  # masked and round-tripped
        new=ex.build_from(back.records)
        self.assertEqual(new.nodes,old.nodes)
        self.assertEqual(dict(new.links),dict(old.links))
        self.assertEqual(new.gaps,old.gaps)
        broken=ex.build_from(dict(rows.records,processes=None),{"processes":"Error: ps: denied"})
        self.assertIn("processes: ps: denied",broken.gaps)

    def test_explore_reads_store(self):
        import time
        from unittest.mock import Mock
        import lucytop.ui.explorer as ex
        self.seed(time.time()-1)
        drawn=[]
        screen=Mock()
        screen.getmaxyx.return_value=(30,100)
        screen.addnstr.side_effect=lambda y,x,text,*a:drawn.append(text)
        keys=iter(["x"]*50)
        def read_key(_):
            if any("PORT" in t or "My App" in t for t in drawn):
                return "\x1b"
            return next(keys)
        a,b=self.raising()
        with a,b:
            ex.explore(screen,read_key,"port:5432")
        self.assertTrue(any("My App" in t or "5432" in t for t in drawn))
        self.assertTrue(any("old" in t for t in drawn))  # the reading's age is in the header

    def test_explore_survives_build_failure(self):
        # Anything from the fetch (e.g. the collect_once fallback) becomes a visible gap; the view stays up.
        from unittest.mock import Mock,patch
        import lucytop.ui.explorer as ex,lucytop.plane.readers as lucy_plane
        drawn=[]
        screen=Mock()
        screen.getmaxyx.return_value=(30,100)
        screen.addnstr.side_effect=lambda y,x,text,*a:drawn.append(text)
        keys=iter(["x"]*20+["!","x","\x1b"])
        with patch.object(lucy_plane,"fetch",side_effect=RuntimeError("fallback exploded")):
            ex.explore(screen,lambda _:next(keys),"port:5432")
            idx=ex.build()
        self.assertTrue(any("fallback exploded" in t for t in drawn))
        self.assertTrue(any("fallback exploded" in g for g in idx.gaps))

    def test_bad_app_line_is_skipped(self):
        import json
        import lucytop.ui.explorer as ex
        raw={"apps":["{not json",json.dumps(self.APPS[0])]}
        idx=ex.build_from(raw)
        self.assertIn(("app","/Applications/My App.app"),idx.nodes)
        self.assertFalse(any(g.startswith("apps: Expecting") for g in idx.gaps))

    def test_build_registers_no_extra_demand(self):
        # A fresh enough stored reading is read as is: no demand row asks the collector for unread 2 MB runs.
        import lucytop.ui.explorer as ex,lucytop.plane.store as store
        self.seed()
        a,b=self.raising()
        with a,b:
            ex.build()
        with store.connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM demand WHERE job='explorer_index'").fetchone()[0],0)

    def test_inspect_fetches_fresh(self):
        import io,contextlib
        from unittest.mock import patch
        import lucytop.ui.explorer as ex,lucytop.plane.readers as lucy_plane
        self.seed()
        real=lucy_plane.fetch
        seen=[]
        def spy(jobs,fresh=False,**kw):
            seen.append(([j.__name__ for j in jobs],fresh))
            return real(jobs,False,**kw)
        out=io.StringIO()
        a,b=self.raising()
        with a,b,patch.object(lucy_plane,"fetch",spy),contextlib.redirect_stdout(out):
            ex.print_search("port:5432")
        self.assertIn((["explorer_index"],True),seen)
        text=out.getvalue()
        self.assertTrue(text.startswith("As of "))
        self.assertIn("PORT  TCP/5432",text)

    def test_explorer_kill_journaled_or_error(self):
        from unittest.mock import patch
        import lucytop.ui.explorer as ex,lucytop.plane.journal as lucy_journal,lucytop.plane.store as store
        def refused(*a):
            raise PermissionError("Operation not permitted")
        with patch.object(ex,"still_same",return_value=True),patch.object(ex.os,"kill",lambda *a:None):
            ex.signal_process("42","worker","SIGTERM")
        with patch.object(ex,"still_same",return_value=False):
            ex.signal_process("43","other","SIGKILL")
        with patch.object(ex,"still_same",return_value=True),patch.object(ex.os,"kill",refused):
            with self.assertRaises(PermissionError):
                ex.signal_process("44","stuck","SIGTERM")
        self.assertEqual(lucy_journal.flush(2),0)
        with store.connect() as db:
            rows=[tuple(r) for r in db.execute("SELECT kind,text FROM journal WHERE source='dashboard' ORDER BY id")]
        self.assertEqual(rows,[("action","Inspector: SIGTERM worker (42) → Sent SIGTERM to 42"),
                               ("error","Inspector: SIGKILL other (43) → Process changed since last reading — refreshed"),
                               ("error","Inspector: SIGTERM stuck (44) → Operation not permitted")])

    def test_action_rechecks_pid(self):
        from unittest.mock import patch
        import lucytop.ui.explorer as ex
        killed=[]
        with patch("lucytop.jobs.metrics.optional",return_value="/usr/bin/other"),patch.object(ex.os,"kill",lambda *a:killed.append(a)):
            self.assertFalse(ex.still_same("42","worker"))
            self.assertEqual(ex.signal_process("42","worker","SIGTERM"),"Process changed since last reading — refreshed")
        self.assertEqual(killed,[])
        with patch("lucytop.jobs.metrics.optional",return_value=""):
            self.assertFalse(ex.still_same("42","worker"))  # exited
        with patch("lucytop.jobs.metrics.optional",return_value="/Applications/G.app/Contents/MacOS/Google Chrome Helper"),\
             patch.object(ex.os,"kill",lambda *a:killed.append(a)):
            self.assertTrue(ex.still_same("42","google chrome"))
            self.assertTrue(ex.still_same("42","Google Chrome H"))  # lsof truncates names: prefix
            self.assertFalse(ex.still_same("42","G"[:0]))
            self.assertFalse(ex.still_same("42","MacOS"))  # a parent folder never matches
            ex.signal_process("42","Google Chrome Helper","SIGTERM")
        self.assertEqual(len(killed),1)


def patch_command_error():
    from unittest.mock import patch
    import lucytop.jobs.metrics as m
    def fake(*args,**kw):
        if args[0]=="ps":
            raise RuntimeError("ps: denied")
        return ""
    import contextlib
    stack=contextlib.ExitStack()
    stack.enter_context(patch.object(m,"command",fake))
    stack.enter_context(patch.object(m,"app_inventory",lambda:[]))
    return stack


def test_t_and_K_signal_the_selected_process_behind_a_marked_confirm(monkeypatch):
    """B12: in the Inspector, t (SIGTERM) and K (SIGKILL) on a process ask ⚠ y/n first, mark @lucy_confirm on the pane
    while asking (MCP refuses a voice's keys then), and act only on y, through signal_process (its live re-check and
    journal entry). Both verbs are destructive and refused to voices."""
    from unittest.mock import Mock
    import lucytop.core.keys as keys
    import lucytop.ui.explorer as ex
    assert {"terminate", "kill"} <= keys.DESTRUCTIVE and {"terminate", "kill"} <= keys.VOICE_REFUSED
    assert keys.lookup("home", "t") == "terminate" and keys.lookup("home", "K") == "kill"
    idx = ex.Index()
    idx.processes("42 1 me S 0.1 0.2 01:00 /bin/sleep\n")
    monkeypatch.setattr(ex, "build", lambda fresh=False: idx)
    monkeypatch.setenv("TMUX_PANE", "%7")
    marks, sent, drawn = [], [], []
    monkeypatch.setattr(ex.m, "optional", lambda *a, **k: marks.append(a) or "")
    monkeypatch.setattr(ex, "signal_process", lambda pid, comm, sig: sent.append((pid, comm, sig)) or f"Sent {sig} to {pid}")
    screen = Mock()
    screen.getmaxyx.return_value = (30, 100)
    screen.addnstr.side_effect = lambda y, x, text, *a: drawn.append(text)
    keys_in = iter(["t", "n", "t", "y", "K", "Y", "\x1b"])
    ex.explore(screen, lambda _: next(keys_in), "pid:42")
    assert sent == [("42", "sleep", "SIGTERM"), ("42", "sleep", "SIGKILL")]
    asked = [t for t in drawn if t.startswith("⚠ ")]
    assert asked and "Stop sleep (PID 42) with SIGTERM? y/n" in asked[0]
    sets = [a for a in marks if "@lucy_confirm" in a and "-u" not in a]
    assert len(sets) == 3 and all(a[a.index("-t")+1] == "%7" for a in sets)
    assert sum(1 for a in marks if "-u" in a and "@lucy_confirm" in a) == 3   # cleared after each answer
    assert any("cancelled" in t for t in drawn) and any("Sent SIGTERM to 42" in t for t in drawn)


@pytest.mark.parametrize("key, row", [("G", "3/3"), ("g", "1/3"), (curses.KEY_END, "3/3"), (curses.KEY_HOME, "1/3")])
def test_tree_first_last_row_and_quit(key, row, monkeypatch):
    """B61 regression: g/G and Home/End go to the process tree's first/last row; B43: t / K show on its footer;
    B64: a branch says its CPU and memory; B40: Q leaves with "quit" (Home then asks ⚠), Esc with nothing."""
    from unittest.mock import Mock
    import lucytop.ui.explorer as ex
    idx = ex.Index()
    idx.processes("1 0 root S 1.0 1.0 01:00 launchd\n10 1 me S 5.0 2.0 01:00 shell\n11 10 me R 3.0 1.0 01:00 worker\n")
    monkeypatch.setattr(ex, "build", lambda fresh=False: idx)
    screen = Mock()
    screen.getmaxyx.return_value = (30, 120)
    drawn = []
    screen.addnstr.side_effect = lambda y, x, text, *a: drawn.append((y, text))
    keys_in = iter([" ", "j", " ", "G" if key in ("g", curses.KEY_HOME) else "g", key, "Q"])
    assert ex.explore(screen, lambda _: next(keys_in), "tree:") == "quit"
    last = [t for y, t in drawn][-40:]
    assert [t for y, t in drawn if t.startswith(("1/", "2/", "3/"))][-1].startswith(row)   # the position line
    assert any("t stop" in t and "K kill" in t for t in last) and any("(branch)" in t for t in last)
