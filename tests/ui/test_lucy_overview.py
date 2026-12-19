import os
import tempfile
import time
import unittest
from unittest.mock import patch
import lucytop.jobs.metrics as m
import lucytop.ui.overview as ui
import lucytop.plane.collector as lucy_collector
import lucytop.plane.store as store


class OverviewTests(unittest.TestCase):
    def setUp(self):
        self.samples = m.Samples()
        self.addCleanup(self.samples.pool.shutdown)

    def test_pid_join_and_duplicate_descriptors(self):
        with patch.object(m,"command",side_effect=[
                "42 alice 17.1 3.0 /Applications/My Server",
                "42 0 com.example.server",
                "p42\ncServer\nf7\nPTCP\nn*:8080\nf8\nPTCP\nn*:8080\nf9\nPUDP\nn*:5353"]):
            rows = m.workloads()
        self.samples.values[m.workloads] = rows
        self.assertEqual(dict(rows)["TCP 42"],"Server · alice · *:8080 · com.example.server")
        self.assertEqual(dict(rows)["UDP sockets"],"1")
        self.assertIn(("TCP 42","Server · *:8080"),ui.panel_rows(self.samples,"network"))
        self.assertIn("alice",dict(ui.panel_rows(self.samples,"access"))["TCP by user"])
        self.assertIn("My Server",dict(ui.panel_rows(self.samples,"resources"))["Top CPU"])

    def test_partial_access(self):
        with patch.object(m,"command",side_effect=[PermissionError("blocked"),RuntimeError("blocked"),"p12\ncApp\nf1\nPTCP\nn*:9000"]):
            self.samples.values[m.workloads] = m.workloads()
        self.assertEqual(dict(ui.panel_rows(self.samples,"network"))["TCP owners"],"1")
        self.assertEqual(dict(ui.panel_rows(self.samples,"access"))["Processes"],"Unavailable")

    def test_seven_panels_while_loading_and_when_denied(self):
        self.assertEqual(len(ui.PANELS),7)
        for name in ui.PANELS:
            self.assertTrue(ui.panel_rows(self.samples,name))
            self.assertTrue(ui.panel_rows(self.samples,name,True))
        self.samples.values[m.docker]=[("Context","desktop-linux"),("Daemon","permission denied")]
        self.assertEqual(dict(ui.panel_rows(self.samples,"docker"))["Daemon"],"Access denied")

class LayoutTests(unittest.TestCase):
    def test_machine_and_storage_share_narrow_left_column(self):
        for width in (68,80,110,160):
            boxes = [ui.panel_rect(i,width,24) for i in range(7)]
            self.assertEqual(boxes[1][0],0)
            self.assertEqual(boxes[5][0],0)
            self.assertEqual(boxes[1][2],boxes[5][2])
            self.assertGreaterEqual(boxes[0][2],22)
            occupied=set()
            for x,y,w,h in boxes:
                cells={(i,j) for i in range(x,x+w) for j in range(y,y+h)}
                self.assertFalse(occupied & cells)
                occupied.update(cells)
            self.assertEqual(len(occupied),(width-1)*22)

    def test_full_height_column_and_center(self):
        self.assertEqual([list(ui.PANELS)[i] for i in ui.ORDER],
                         ['info','storage','resources','docker','access','network','apps'])
        for rail,width,height,indices in [(True,26,45,ui.RAIL),(False,118,23,ui.CENTER)]:
            seen=set()
            for i in indices:
                x,y,w,h=ui.split_rect(i,width,height,rail)
                cells={(a,b) for a in range(x,x+w) for b in range(y,y+h)}
                self.assertFalse(seen & cells)
                seen.update(cells)
            self.assertEqual(len(seen),(width-1)*(height-1))

class GlanceTests(unittest.TestCase):
    def test_priority(self):
        rows=[("Containers","2 running · 3 total"),("web","Up 2 hours"),("db","Exited (137)"),("Context","local")]
        self.assertEqual(ui.glance("docker",rows)[1:3],[("Alerts","1"),("db","Exited (137)")])
        self.assertFalse(ui.issue_status("Exited (0)"))
        self.assertTrue(ui.issue_status("Access denied"))

    def test_meter_alignment_and_width(self):
        for width in (18,24,32,48):
            readings=[ui.compact_line(key,42.5,width) for key in ("CPU","GPU","RAM est.")]
            self.assertEqual(len({len(text) for key,text in readings}),1)
            for key,text in readings:
                self.assertLessEqual(len(key)+len(text)+1,width)
                self.assertTrue(text.endswith("42.5%"))

class RailHeightTests(unittest.TestCase):
    def test_short_cards_yield_space(self):
        self.assertEqual(ui.rail_heights(45,[12,6,50]),[14,8,23])
        self.assertEqual(ui.rail_heights(45,[12,6,3]),[14,8,23])
        for n in range(9,110):
            heights=ui.rail_heights(n,[24,10,39])
            self.assertEqual(sum(heights),n)
            self.assertGreaterEqual(min(heights),3)

class PythonLabels(unittest.TestCase):
    def test_instances(self):
        apps=[dict(name="Python",pid=str(i),state="Open") for i in (12,13,14)]
        with patch.object(m,"python_argv",side_effect=[["python","/project/run.py","--token","secret"],["python","-m","http.server"],[]]),patch.object(m,"optional",return_value="p14\nn/tmp/analysis"):
            rows=m.app_labels(apps)
        self.assertEqual([name for name,state in rows],["Python  run.py  PID 12","Python  http.server  PID 13","Python  cwd analysis  PID 14"])
        self.assertEqual(m.python_task(["python","-c","private code"]),"inline code")

class ResourceGridTests(unittest.TestCase):
    def test_core_ticks(self):
        self.assertEqual(m.cpu_usage((0,0,0,0),(3,2,5,0)),50.0)
        self.assertEqual(m.cpu_usage((0,)*4,(0,)*4),"Unavailable")
        self.assertEqual(m.cpu_usage((2**32-1,0,0,0),(0,0,1,0)),50.0)

    def test_grid(self):
        rows=[("CPU",50.0)]+[(f"Core {i}",float(i)) for i in range(14)]
        rows.extend([("RAM est.",50.0),("Active+wired+zip","24 / 48 GiB"),("Wired","4.25 GiB")])
        for width in (24,36,48):
            lines=ui.resource_grid(rows,width)
            text=" ".join(v for k,v in lines)
            self.assertTrue(all(len(v)<=width for k,v in lines))
            self.assertIn("Renderer",text)
            self.assertIn("Tiler",text)
            self.assertTrue(all(f"C{i:02}" in text for i in range(14)))
            self.assertIn("4.25",text)

    def test_resource_spacing(self):
        rows=[("CPU",12.0),("Top CPU","10% a very long program name"),("GPU",0.0)]
        for height in (12,28):
            lines=ui.resource_grid(rows,32,height)
            self.assertEqual(lines.count(("@gap","")),3)
            for style in ("@RAM","@GPU"):
                index=next(i for i,(k,v) in enumerate(lines) if k==style)
                self.assertEqual(lines[index-1],("@gap",""))
            self.assertTrue(all(len(text)<=32 for _,text in lines))

    def test_top_process_links(self):
        rows=[("Top CPU","105.5% Long Render Process · user · PID 1234"),
              ("Top CPU","22.2% Second · user · PID 2345"),
              ("Top RAM","8.4% Browser · user · PID 3456")]
        for width in (22,32,50):
            for verbose in (False,True):
                lines=ui.resource_grid(rows,width,verbose=verbose)
                links=[v.link for _,v in lines if hasattr(v,"link")]
                self.assertEqual({p for _,_,p in links},{"1234","3456"}|({"2345"} if verbose else set()))
                self.assertTrue(all(len(v)<=width for _,v in lines))


class SnapshotPlaneTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for p in (patch.dict(os.environ, HOME=tmp.name), patch.object(store, "local_host", lambda: "snaphost")):
            p.start()
            self.addCleanup(p.stop)
        with store.connect() as db:
            for job in ui.GROUPS["resources"]:
                store.write(db, "snaphost", job.__name__, [(job.__name__.upper()+" label", "stored-"+job.__name__)], 2)

    def test_snapshot_reads_store_without_running_jobs(self):
        with patch.object(lucy_collector, "collect_once", side_effect=AssertionError("collected")):
            text = ui.snapshot_text("resources")
        self.assertTrue(text.startswith("As of "), text)
        first = text.splitlines()[0]
        self.assertRegex(first, r"^As of \d\d:\d\d:\d\d \u00b7 oldest reading \d+s old$")
        self.assertIn("stored-cpu", text)
        self.assertIn("stored-memory", text)

    def test_docker_snapshot_shows_stats_from_stored_records(self):
        """C1: the docker rows in the store are stable facts; the snapshot still shows the stats, from .records."""
        record = dict(id="c"*64, name="web", image="nginx", state="running", status="Up", health="—", ports="",
                      stats=dict(CPUPerc="7.5%", MemUsage="10MiB / 1GiB", PIDs="3", NetIO="1kB / 2kB", BlockIO="0B / 0B"))
        with store.connect() as db:
            store.write(db, "snaphost", "docker", store.Records([("Context", "default"), ("Containers", "1"), ("Container · web", "running · nginx")], [record]), 5, kind="state")
            store.write(db, "snaphost", "inventory", [("Docker CLI", "29")], 60, kind="state")
            store.write(db, "snaphost", "docker_usage", [("Docker storage", "No data")], 60, kind="state")
        with patch.object(lucy_collector, "collect_once", side_effect=AssertionError("collected")):
            text = ui.snapshot_text("docker", collect=False)
        self.assertIn("7.5%", text)
        self.assertIn("web", text)

    def test_snapshot_fresh_collects(self):
        from lucytop.plane import api
        original, requests = api._state, []
        def daemon_state(params):
            if params.get("refresh"):
                requests.append(params["jobs"])
                with store.connect() as db:
                    for name in params["jobs"]:
                        store.write(db, "snaphost", name, [("X", "fresh-value")], 2)
            return original(params)
        server = api.Server()
        try:
            self.assertTrue(server.start(), server.error)
            with patch.object(api, "_state", side_effect=daemon_state), \
                    patch.object(lucy_collector, "collect_once", side_effect=AssertionError("client collected")):
                text = ui.snapshot_text("resources", fresh=True)
        finally:
            server.stop()
        self.assertEqual(requests, [[job.__name__ for job in ui.GROUPS["resources"]]])
        self.assertIn("fresh-value", text)
        self.assertNotIn("stored-cpu", text)

    def test_report_has_live_header(self):
        import lucytop.cli as lucytop
        with patch.object(lucytop, "section", return_value=["x"]):
            lines = lucytop.report()
        self.assertRegex(lines[0], r"^Live \u00b7 collected \d\d:\d\d:\d\d$")
