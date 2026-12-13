import json
import os
import unittest
from unittest.mock import patch
import lucytop.jobs.metrics as metrics
import lucytop.ui.services as services


class ServiceTests(unittest.TestCase):
    def test_restarted_job(self):
        with patch.object(metrics,"command",side_effect=["","42 -9 com.apple.finder\n- 0 idle",""]):
            rows=metrics.workloads()
        self.assertIn(("Last exit -9","com.apple.finder"),rows)
        self.assertIn(("User 42","com.apple.finder"),rows)
        self.assertEqual(dict(rows)["Nonzero exits"],"1")

    def test_observation(self):
        rows=[("Last exit 1","test")]
        seen=services.track_exits(rows,{},"before")
        self.assertEqual(services.track_exits(rows,seen,"now"),seen)
        self.assertEqual(services.track_exits([],seen,"now"),{})
        self.assertEqual(services.track_exits([("Last exit -9","test")],seen,"now"),{("test",-9):"now"})

    def test_log_matching(self):
        def event(label,reason):
            return json.dumps(dict(eventMessage=f"[gui/{os.getuid()}/{label} [42]]: exited due to {reason}",
                                   timestamp="2026-12-09 11:30:00.000000-0500"))
        events=services.exit_events(lambda *a,**kw:event("test","exit(1)")+"\n"+event("other","signal SIGKILL"))
        self.assertEqual([item[:2] for _,item in events],[("test",1),("other",-9)])
        exits=list(services.tables([("Last exit 1","test"),("Last exit 2","other")],events,{("other",2):"now"}))[2][2]
        self.assertTrue(exits[0][2].startswith("Exit "))
        self.assertEqual(exits[1][2],"First seen now")
        self.assertIn("SIGKILL",services.meaning(-9))

    def test_columns(self):
        rows=[("TCP 42","redis-server · alice · *:6379, [::1]:6379, 127.0.0.1:80"),
              ("User 42","homebrew.mxcl.redis")]
        _,headers,records=list(services.tables(rows))[3]
        self.assertEqual(headers[:3],("Port","IP","State"))
        self.assertEqual(records[0][:3],("80","127.0.0.1","LISTEN"))
        self.assertEqual(len(records),3)
        self.assertIn("Redis",records[1][-1])
        self.assertEqual(services.purpose("example.unknown"),"Unknown")
        for width in (32,75,120):
            lines=list(services.format_table(headers,records,width))
            self.assertTrue(all(len(line)<=width for _,line in lines))
            self.assertIn("Basic function"," ".join(line for _,line in lines))

    def test_malformed_xml_declaration(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        with TemporaryDirectory() as home, patch.dict(os.environ, {"HOME":home}):
            folder=Path(home)/"Library"/"LaunchAgents"
            folder.mkdir(parents=True)
            (folder/"example.badxml.plist").write_bytes(b'<?xml version=bad?>')
            self.assertEqual(services.purpose("example.badxml"),"Unknown")
            self.assertEqual(services.purpose("example.badxml","redis-server"),"Serves the Redis data store")

    def test_daemons_and_activity(self):
        with patch.object(metrics,"command",return_value="services = {\n 42 - com.apple.sharingd\n 0 (pe) example.idle\n}"):
            rows=metrics.system_jobs()
        rows.extend([("Processes by user","alice · 12"),("TCP by user","alice · 1 listening processes"),
                     ("TCP 42","sharingd · alice · *:8888"),("TCP owners","1")])
        groups={name:records for name,_,records in services.tables(rows)}
        self.assertEqual(groups["Activity by user"],[("alice","12","1")])
        self.assertEqual(groups["System daemons | running"][0][:3],("42","com.apple.sharingd","8888"))
        self.assertEqual(groups["System daemons | loaded, no PID"][0][0],"example.idle")
        self.assertEqual(dict(groups["Activity"])["System without PID"],"1")

    def test_system_jobs_rows_are_keyed_by_label(self):
        """I1: one row per launchd label, valued by its PID or inactive; the tables read them as before."""
        with patch.object(metrics,"command",return_value="services = {\n 42 - com.apple.sharingd\n 0 (pe) example.idle\n}"):
            rows=metrics.system_jobs()
        self.assertEqual(rows,[("System jobs","1"),("System · com.apple.sharingd","PID 42"),("System · example.idle","inactive")])
        self.assertEqual(services.launchd_rows(rows),[("System jobs","1"),("System 42","com.apple.sharingd"),("System inactive","example.idle")])

    def test_cross_panel_program(self):
        rows=[("Program 42","/Applications/Example App.app/Contents/MacOS/helper"),
              ("User 42","example.helper"),("Top CPU","30% helper · alice · PID 42"),
              ("TCP 42","helper · alice · *:8080")]
        groups={name:(headers,records) for name,headers,records in
                [*services.tables(rows),*services.process_table(rows)]}
        for key in ("Top CPU","TCP listeners","User jobs | running"):
            headers,records=groups[key]
            self.assertEqual(records[0][headers.index("Program")],"Example App")

    def test_program_click(self):
        from lucytop.ui.explorer import Index,program_view,detail_groups
        idx=Index()
        app="/Applications/Example App.app/Contents/MacOS/"
        idx.processes(f"42 1 a S 1 2 00:03 {app}main\n43 42 a S 0 1 00:01 {app}helper\n44 1 a S 0 1 00:01 /Other/Example App.app/Contents/MacOS/main")
        idx.services("43 0 example.helper","user")
        idx.sockets("p43\nf2\nPTCP\nn*:8080\nTST=LISTEN")
        idx.files("p42\nftxt\nn/usr/lib/example.dylib")
        name=services.program_name(app+"helper")
        node=program_view(idx,name)
        self.assertEqual(idx.nodes[node]["Processes"],"2")
        self.assertNotIn(("pid","44"),idx.links[node])
        self.assertTrue({"Processes","Services","Local ports","Mapped libraries"} <= set(dict(detail_groups(idx,node))))
        for width in (24,42,100):
            lines=services.format_table(("PID","Job","Program"),[("43","example.helper",name)],width)
            links=[line.link for _,line in lines if hasattr(line,"link")]
            self.assertTrue(links)
            self.assertTrue(all(target.path==app+"helper" for _,_,target in links))
