import unittest
from lucy_explorer import Index
import lucy_overview as ui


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
        from lucy_explorer import family,ancestors,detail_groups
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
        from lucy_explorer import family,ancestors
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
        from lucy_explorer import status_line
        idx=Index()
        idx.processes("42 1 alice S+ 2.1 3.0 01:20 worker")
        self.assertEqual(status_line(idx,("pid","42"),15),"Sleeping")
        self.assertEqual(status_line(idx,("pid","42"),52),"Sleeping   CPU 2.1%   RAM 3.0%   up 01:20   alice")

    def test_binding_and_past_exit(self):
        from lucy_explorer import status_line
        idx=Index()
        idx.sockets("p42\nf3\nPTCP\nn127.0.0.1:5432\nTST=LISTEN")
        self.assertEqual(status_line(idx,("port","TCP/5432"),80),"Listening   1 process   1 socket   Loopback only")
        idx.services("42 1 demo","user")
        self.assertEqual(status_line(idx,("service","user/demo"),80),"Running   user job   PID 42   Last status 1")
