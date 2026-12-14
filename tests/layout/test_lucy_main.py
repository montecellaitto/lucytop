import time
import shlex
import unittest
import pytest
from unittest.mock import patch
from subprocess import CompletedProcess
import lucytop.cli as app


class MainPageTests(unittest.TestCase):
    def test_create_then_attach(self):
        opts = {}
        titles = {}
        calls = []
        ids = iter(["%10","%11","%12","%13","%14","%15","%16"])
        def call(*args):
            calls.append(args)
            if args[0] in ("new-session","split-window"):
                return next(ids)
            if args[0]=="list-panes":
                return "\n".join(f"{p} 0 {t}" for p,t in titles.items())
            if args[0]=="set-option" and "-p" in args:
                titles[args[3]]=args[-1]
            elif args[0]=="set-option":
                opts[args[-2]]=args[-1]
            if args[0]=="show-options":
                return opts.get(args[-1],"")
            return ""
        with patch.object(app.shutil,"get_terminal_size",return_value=__import__("os").terminal_size((268,52))), patch.object(app.shutil,"which",return_value="/bin/mock"), patch.object(app,"main_call",call), patch("subprocess.run") as run, patch("os.execvp") as attach:
            for code in (1,0):
                run.return_value=CompletedProcess([],code,"","")
                app.main_page()
                if code:
                    created=len(calls)
            self.assertEqual(attach.call_count,2)
            splits=[a for a in calls if a[0]=="split-window"]
            # Reattach adds no panes: a restarted Lazy recreates its own feed and header.
            self.assertEqual(len(splits),5)
            self.assertEqual(splits[0][-1],"--connections-pane")
            self.assertEqual(titles["%11"],"Connections     F3")
            self.assertEqual(splits[1][splits[1].index("-c")+1],app.REPO)
            self.assertEqual(splits[1][-2:],("--launch","C"))
            self.assertEqual(titles["%12"],"Lucy Claude     F4")
            respawns=[a for a in calls[created:] if a[0]=="respawn-pane"]
            self.assertEqual(sorted(a[a.index("-t")+1] for a in respawns),["%10","%11","%13","%14","%15"])
            self.assertTrue(all("-k" in a for a in respawns))
            self.assertIn("-f",splits[2])
            self.assertIn("-h",splits[2])
            self.assertIn("--rail",splits[2])
            self.assertIn("-b",splits[2])
            self.assertIn("--system-log-pane",splits[3])
            self.assertIn("%13",splits[3])
            self.assertIn("--lazy",splits[4])
            self.assertIn("-f",splits[4])
            self.assertEqual(opts["@lucy_Rail"],"%13")
            self.assertEqual(opts["@lucy_B"],"%15")
            self.assertIn("%10",splits[0])
            self.assertNotIn("/bin/zsh",splits[0])
            self.assertIn("%11",splits[1])
            self.assertFalse(any(a[0]=="new-window" for a in calls))
            self.assertEqual(opts["@lucy_C"],"%12")
            app.main_focus("T")
            self.assertEqual(calls[-1],("select-pane","-t","%11"))
            app.main_focus("C")
            self.assertEqual(calls[-1],("select-pane","-t","%12"))

    def test_sizing_and_global_bar(self):
        for width, height in [(80,24),(138,35),(150,44),(222,44),(260,64)]:
            wide,small,right,bottom=app.main_geometry(width,height)
            if not small:
                self.assertGreaterEqual((width-app.rail_width(width)-1-(right+1 if wide else 0)-1)//2,68)
                self.assertGreaterEqual(bottom,17)
                self.assertGreaterEqual(right,44)
        with patch.object(app,'main_call',return_value='%1') as call:
            app.bottom_bar(True)
            args=[c.args for c in call.call_args_list]
            self.assertIn(('set-option','-t','main','status-position','bottom'),args)
            self.assertIn('MouseDown1Status',args[-1])
            self.assertNotIn(';',args[-1])

    def test_full_column_at_all_sizes(self):
        for width,height in [(80,24),(140,36),(180,42),(268,52)]:
            calls=[]
            def call(*args):
                calls.append(args)
                if args[0]=="show-options":
                    return "%1" if args[-1]=="@lucy_Home" else ""
                return "%5"
            with patch.object(app,"main_call",call):
                app.add_lazy(width,height)
            split=next(a for a in calls if a[0]=="split-window")
            self.assertIn("-f",split)
            self.assertIn("-h",split)
            self.assertNotIn("-Z",str(calls))
            if width>=140:
                self.assertGreaterEqual(int(split[split.index("-l")+1]),52)

    def restore(self,listing,options=None):
        calls=[]
        options=options or {}
        def call(*args):
            calls.append(args)
            if args[0]=="list-panes":
                return listing
            if args[0]=="show-options":
                return options.get(args[-1],"")
            if args[0]=="split-window":
                return "%6"
            return ""
        with patch.object(app,"main_call",call), patch.object(app.lucy_config,"claude_cli",return_value="/x/claude"):
            home=app.restore_main()
        respawns={a[a.index("-t")+1]:a for a in calls if a[0]=="respawn-pane"}
        self.assertEqual(len(respawns),len([a for a in calls if a[0]=="respawn-pane"]))
        return home,calls,respawns

    HOME="%1 0 Dashboard     F2"
    CONN="Connections     F3"
    LUCY="Lucy Claude     F4"

    def test_repair_missing_and_dead(self):
        home,calls,respawns=self.restore(f"{self.HOME}\n%2 1 {self.CONN}\n%4 0 Lazy Terminal F5\n%5 0 System F6",
                                         {"@lucy_C":"%99"})
        self.assertEqual(home,"%1")
        self.assertEqual(sorted(respawns),["%1","%2","%4","%5"])
        self.assertTrue(all("-k" in a for a in respawns.values()))
        self.assertEqual(respawns["%1"][-2:],("--overview","--main-pane"))
        self.assertEqual(respawns["%5"][-1],"--rail")
        self.assertEqual(respawns["%4"][-7:],("-t","%4","/usr/bin/env","LUCY_DASHBOARD=1",app.sys.executable,
                                               app.LAUNCHER,"--lazy"))
        self.assertEqual(respawns["%2"][-1],"--connections-pane")
        self.assertIn(("set-option","-t","main","@lucy_C","%6"),calls)
        split=next(a for a in calls if a[0]=="split-window")
        self.assertEqual(split[-2:],("--launch","C"))
        self.assertEqual(split[split.index("-c")+1],app.REPO)
        self.assertIn(("set-option","-p","-t","%6","@lucy_title",self.LUCY),calls)
        self.assertFalse(any(a[0]=="kill-session" for a in calls))

    def test_restore_upgrades_old_layouts_once(self):
        # F3 was a Zsh, then LucyTop Claude; F4 was plain Claude Code. All become the new panes.
        for f3 in ("Terminal     F3","LucyTop Claude     F3"):
            listing=f"{self.HOME}\n%2 0 {f3}\n%3 0 Claude Code     F4"
            _,calls,respawns=self.restore(listing,{"@lucy_T":"%2","@lucy_C":"%3"})
            self.assertEqual(respawns["%2"][-1],"--connections-pane")
            self.assertIn(("set-option","-p","-t","%2","@lucy_title",self.CONN),calls)
            lucy=respawns["%3"]
            self.assertIn("-k",lucy)
            self.assertEqual(lucy[lucy.index("-c")+1],app.REPO)
            self.assertEqual(lucy[-4:],(app.sys.executable,app.os.path.abspath(app.lucy_panes.__file__),"--launch","C"))
            self.assertIn(("set-option","-p","-t","%3","@lucy_title",self.LUCY),calls)
            self.assertFalse(any(a[0] in ("kill-pane","split-window") for a in calls))
        # Once retitled, the live Lucy Claude is persistent and kept.
        _,calls,respawns=self.restore(f"{self.HOME}\n%2 0 {self.CONN}\n%3 0 {self.LUCY}",{"@lucy_T":"%2","@lucy_C":"%3"})
        self.assertEqual(sorted(respawns),["%1","%2"])

    def test_restore_finds_panes_by_title(self):
        _,calls,respawns=self.restore(f"{self.HOME}\n%2 0 {self.CONN}\n%3 0 {self.LUCY}")
        self.assertIn(("set-option","-t","main","@lucy_T","%2"),calls)
        self.assertIn(("set-option","-t","main","@lucy_C","%3"),calls)
        self.assertNotIn("%3",respawns)

    def test_restore_keeps_live_persistent(self):
        _,calls,respawns=self.restore(f"{self.HOME}\n%2 0 {self.CONN}\n%3 1 {self.LUCY}",
                                      {"@lucy_T":"%2","@lucy_C":"%3"})
        self.assertNotIn("-k",respawns["%3"])
        self.assertEqual(respawns["%3"][-2:],("--launch","C"))

    def test_restore_respawns_nonpersistent_live(self):
        _,calls,respawns=self.restore(f"{self.HOME}\n%2 0 {self.CONN}\n%3 0 {self.LUCY}\n%7 0 System Logs     F7",
                                      {"@lucy_Home":"%1","@lucy_T":"%2","@lucy_C":"%3","@lucy_Logs":"%7"})
        self.assertEqual(sorted(respawns),["%1","%2","%7"])
        self.assertIn("-k",respawns["%1"])
        self.assertEqual(respawns["%7"][-1],"--system-log-pane")
        with patch.object(app.lucy_panes,"persistent",return_value=True):
            _,_,respawns=self.restore(f"{self.HOME}\n%2 0 {self.CONN}",{"@lucy_Home":"%1","@lucy_T":"%2"})
        self.assertEqual(respawns,{})

    def test_restore_retitles_old_dashboard_and_logs(self):
        # The owner's live layout (2ff139b) titles F2 "LucyTop     F2" and F7 "System Logs     F7".
        old=f"%1 0 LucyTop     F2\n%2 0 {self.CONN}\n%3 0 {self.LUCY}\n%7 0 System Logs     F7\n%5 0 System   F6"
        ids={"@lucy_Home":"%1","@lucy_T":"%2","@lucy_C":"%3","@lucy_Logs":"%7","@lucy_Rail":"%5"}
        home,calls,respawns=self.restore(old,ids)
        self.assertEqual(home,"%1")
        self.assertIn(("set-option","-p","-t","%1","@lucy_title",app.DASHBOARD_TITLE),calls)
        self.assertIn(("set-option","-p","-t","%7","@lucy_title",app.LOGS_TITLE),calls)
        self.assertEqual(app.DASHBOARD_TITLE,"Dashboard     F2")
        self.assertEqual(app.LOGS_TITLE,"Logs     F7")
        # Same panes, one respawn each at most (what restore already does for non-persistent ones), nothing new.
        self.assertEqual(sorted(respawns),["%1","%2","%5","%7"])
        self.assertFalse(any(a[0] in ("split-window","kill-pane","new-window") for a in calls))
        self.assertFalse(any(a[:2]==("set-option","-t") and a[3] in ids and a[4]!=ids[a[3]] for a in calls if len(a)>4))

    def test_restore_retitles_old_rail_in_place(self):
        old=f"%1 0 Dashboard     F2\n%2 0 {self.CONN}\n%3 0 {self.LUCY}\n%5 0 System   F6"
        ids={"@lucy_Home":"%1","@lucy_T":"%2","@lucy_C":"%3","@lucy_Rail":"%5"}
        with patch.object(app.lucy_panes,"persistent",return_value=True):
            _,calls,respawns=self.restore(old,ids)
        self.assertEqual(app.RAIL_TITLE,"Rail     F6")
        self.assertIn(("set-option","-p","-t","%5","@lucy_title","Rail     F6"),calls)
        self.assertEqual(respawns,{})
        self.assertFalse(any(a[0] in ("split-window","kill-pane") for a in calls))
        _,calls,_=self.restore(old.replace("System   F6","Rail     F6"),ids)
        self.assertFalse(any(a[0]=="set-option" and "@lucy_title" in a and "%5" in a for a in calls))

    def test_restore_old_titles_found_without_saved_ids(self):
        old=f"%1 0 LucyTop     F2\n%2 0 {self.CONN}\n%3 0 {self.LUCY}\n%7 0 System Logs     F7"
        _,calls,_=self.restore(old)
        for key,pane in (("Home","%1"),("T","%2"),("C","%3"),("Logs","%7")):
            self.assertIn(("set-option","-t","main","@lucy_"+key,pane),calls)

    def test_restore_retitle_does_not_restart_persistent_panes(self):
        # A Dashboard or Logs made persistent in personal settings is only retitled, never restarted for the rename.
        old=f"%1 0 LucyTop     F2\n%2 0 {self.CONN}\n%3 0 {self.LUCY}\n%7 0 System Logs     F7"
        with patch.object(app.lucy_panes,"persistent",return_value=True):
            _,calls,respawns=self.restore(old,{"@lucy_Home":"%1","@lucy_T":"%2","@lucy_C":"%3","@lucy_Logs":"%7"})
        self.assertEqual(respawns,{})
        self.assertIn(("set-option","-p","-t","%1","@lucy_title",app.DASHBOARD_TITLE),calls)
        self.assertIn(("set-option","-p","-t","%7","@lucy_title",app.LOGS_TITLE),calls)

    def test_restore_new_titles_are_stable(self):
        new=f"%1 0 Dashboard     F2\n%2 0 {self.CONN}\n%3 0 {self.LUCY}\n%7 0 Logs     F7"
        with patch.object(app.lucy_panes,"persistent",return_value=True):
            _,calls,respawns=self.restore(new,{"@lucy_Home":"%1","@lucy_T":"%2","@lucy_C":"%3","@lucy_Logs":"%7"})
        self.assertEqual(respawns,{})
        self.assertFalse(any(a[0]=="set-option" and "@lucy_title" in a for a in calls))

    def test_restore_t_never_adopts_a_logs_pane(self):
        for title in ("System Logs     F7","Logs     F7"):
            _,calls,_=self.restore(f"%1 0 Dashboard     F2\n%2 0 {self.CONN}\n%7 0 {title}",{"@lucy_T":"%7"})
            self.assertIn(("set-option","-t","main","@lucy_T","%2"),calls)

    def test_status_bar_uses_owner_names(self):
        calls=[]
        def call(*args):
            calls.append(args)
            return "%1" if args[0]=="show-options" else ""
        with patch.object(app,"main_call",call):
            app.bottom_bar(False)
        bars=" ".join(a[-1] for a in calls if a[:3]==("set-option","-t","main") and a[3].startswith("@bar_"))
        for text in ("F2 Dashboard","F2 Dash","F7 Logs","F8 Lucy Control","F8 Ctl","F6 Rail"):
            self.assertIn(" "+text+" ",bars)
        self.assertNotIn("System Logs",bars)
        self.assertNotIn("F2 Home",bars)
        self.assertNotIn("F6 Machine",bars)

    def test_reflow_leaves_fresh_lazy_companions_alone(self):
        ids={"@lucy_Home":"%1","@lucy_Rail":"%2","@lucy_B":"%3","@lucy_T":"%4"}
        for companions,expected in ((True,1),(False,0)):
            calls=[]
            def call(*args):
                calls.append(args)
                return ids.get(args[-1],"") if args[0]=="show-options" else "%9"
            with patch.object(app,"main_call",call):
                app.reflow_main(268,52,True,companions=companions)
            self.assertEqual(len([a for a in calls if a[0]=="split-window"]),expected)
            self.assertIn(("move-pane","-d","-f","-h","-l",str(app.main_geometry(268,52)[2]),"-s","%3","-t","%1"),calls)

    def test_window_resize_preserves_column(self):
        for width,height in [(268,52),(138,35),(80,24),(230,60)]:
            info=f"{width}|{height-1}|0|%3|%4|%1|%5|%6"
            def reply(*args):
                if args[0]=="display-message" and "#{window_width}" in args[-1]:
                    return info
                return "150 60" if args[0]=="display-message" else ""   # every Lazy pane in one column
            with patch.object(app,"main_call",side_effect=reply) as call:
                app.resize_current()
            self.assertIn("@lucy_resize_pending",call.call_args_list[1].args)
            batch=call.call_args.args
            self.assertEqual(batch.count("resize-pane"),6)
            sizes={}
            for index,token in enumerate(batch):
                if token=="resize-pane":
                    pane,axis,value=batch[index+2:index+5]
                    sizes[pane,axis]=int(value)
            self.assertEqual(sizes["%4","-x"],app.main_geometry(width,height)[2])
            self.assertEqual(sizes["%3","-x"],app.rail_width(width))
            self.assertNotIn(("%5","-x"),sizes)
            self.assertNotIn(("%6","-x"),sizes)
            self.assertGreaterEqual(height-4-sizes["%6","-y"]-sizes["%5","-y"],5)
            self.assertFalse(set(batch)&{"move-pane","select-pane","respawn-pane","kill-pane","-Z"})

    def test_resize_rejoins_stranded_lazy_companions(self):
        # Live bug: a fresh Lazy made its feed and banner while F5 was being moved; they were left in
        # a column of their own beside Home, squeezing Lucy Claude to 4 columns.
        columns={"%4":"154 61","%5":"118 35","%6":"118 35"}
        moves=[]
        def reply(*args):
            if args[0]=="display-message" and "#{window_width}" in args[-1]:
                return "215|57|0|%3|%4|%1|%5|%6|%7"
            if args[0]=="display-message":
                return columns[args[3]]
            if args[0]=="move-pane":
                moves.append(args)
            return ""
        with patch.object(app,"main_call",side_effect=reply):
            app.resize_current()
        self.assertEqual([(m[-3],m[-1]) for m in moves],[("%5","%4"),("%6","%4")])
        self.assertIn("-b",moves[1])            # the banner goes above Lazy, the feed below
        self.assertNotIn("-b",moves[0])

    def test_resize_ignores_zoom_and_partial_setup(self):
        with patch.object(app,"main_call",return_value="180|42|0|%3||%1||") as call:
            app.resize_current()
        self.assertEqual(call.call_count,1)

    def test_resize_while_zoomed_is_deferred_until_unzoom(self):
        with patch.object(app,"main_call",return_value="180|42|1|%3|%4|%1|%5|%6") as call:
            app.resize_current()
        self.assertEqual(call.call_count,2)
        self.assertEqual(call.call_args.args,("set-option","-t","main","@lucy_resize_pending","1"))
        self.assertFalse(any("resize-pane" in c.args for c in call.call_args_list))

    def test_resize_hook(self):
        with patch.object(app,"main_call") as call:
            app.install_resize_hook()
        hooks={c.args[3]:c.args[4] for c in call.call_args_list}
        args=hooks["window-resized[71]"]
        self.assertIn("run-shell -b",args)
        self.assertIn("--resize-main",args)
        unzoom=hooks["window-layout-changed[71]"]
        # Only when a resize was deferred and the window is no longer zoomed;
        # the flag is cleared first so size_main's own resizes don't loop.
        self.assertIn("#{&&:#{@lucy_resize_pending},#{==:#{window_zoomed_flag},0}}",unzoom)
        self.assertLess(unzoom.index("-u -t main @lucy_resize_pending"),unzoom.index("run-shell"))
        self.assertIn("--resize-main",unzoom)



class PauseKeyTests(unittest.TestCase):
    MARKS="#{@lucy_paused} #{@lucy_decisions} "

    def bound(self,calls):
        binds=[a for a in calls if a[:3]==("bind-key","-n","F12")]
        self.assertEqual(len(binds),1)
        self.assertEqual(binds[0][3:5],("run-shell","-b"))
        self.assertTrue(binds[0][5].endswith("lucytop.py --pause toggle >/dev/null 2>&1 || true"))   # never into view mode, even when it fails
        self.assertIn(app.LAUNCHER,binds[0][5])

    def test_pause_key_bound_on_both_windows(self):
        calls=[]
        opts={"@lucy_Home":"%1","@lucy_Rail":"%2","@lucy_Logs":"%3","@lucy_B":"%4","@lucy_T":"%5","@lucy_C":"%6"}
        def call(*args):
            calls.append(args)
            if args[0]=="show-options":
                return opts.get(args[-1],"")
            if args[0]=="list-panes":
                return "%1 0 Dashboard     F2"
            return ""
        with patch.object(app.shutil,"get_terminal_size",return_value=__import__("os").terminal_size((268,52))), \
             patch.object(app.shutil,"which",return_value="/bin/mock"), patch.object(app,"main_call",call), \
             patch.object(app,"restore_main",return_value="%1"), patch.object(app,"reflow_main"), patch.object(app,"add_lazy"), \
             patch("subprocess.run",return_value=CompletedProcess([],0,"","")), patch("os.execvp"), \
             patch.object(app.lucy_marks,"refresh_soon") as marked:
            app.main_page()
        self.bound(calls)
        marked.assert_called_once_with()   # a stored pause or waiting decisions show at once
        right=[a for a in calls if a[:4]==("set-option","-t","main","status-right")]
        self.assertTrue(right and right[-1][-1].startswith(self.MARKS))
        fmt=[a for a in calls if a[:4]==("set-option","-t","main","status-format[0]")]
        self.assertTrue(fmt and fmt[-1][-1].startswith(self.MARKS))
        calls.clear()
        ids=iter(["%20","%21","%22","%23","%24"])
        def page(*args):
            calls.append(args)
            if args[0]=="list-windows":
                return "@1 LucyTop"
            if args[0] in ("new-window","split-window"):
                return next(ids)
            return ""
        with patch.object(app,"main_call",page), patch.object(app.lucy_marks,"refresh_soon") as marked:
            app.control_page()
        self.bound(calls)
        marked.assert_called_once_with()


class EnsureCollectorTests(unittest.TestCase):
    def setUp(self):
        import os, tempfile
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p=patch.dict(os.environ,HOME=self.tmp.name,LUCYTOP_COLLECTOR_LABEL="io.lucytop.collector.unit")
        p.start()
        self.addCleanup(p.stop)
        self.calls=[]
        self.windows=""

    def call(self,*args):
        self.calls.append(args)
        return self.windows if args[0]=="list-windows" else ""

    def beat(self,scope):
        import lucytop.plane.store as store
        with store.connect() as db:
            store.beat(db,store.local_host(),1,scope)

    def test_ensure_collector_prefers_running(self):
        import lucytop.plane.service as lucy_service
        self.beat("service")
        with patch.object(lucy_service,"install") as install:
            self.assertEqual(app.ensure_collector(self.call),"running")
        install.assert_not_called()
        self.assertFalse(any(a[0]=="new-window" for a in self.calls))

    def test_interactive_heartbeat_alone_is_not_running(self):
        import lucytop.plane.service as lucy_service
        lucy_service.set_disabled(True)
        self.beat("interactive")
        self.assertEqual(app.ensure_collector(self.call),"window")

    def test_ensure_collector_installs_service(self):
        import lucytop.plane.service as lucy_service
        with patch.object(lucy_service,"install",return_value="Installed x") as install, \
             patch.object(lucy_service,"status",return_value={"installed":False}):
            self.assertEqual(app.ensure_collector(self.call),"service")
        install.assert_called_once_with(app.timed_run)
        self.assertFalse(any(a[0]=="new-window" for a in self.calls))
        with patch.object(lucy_service,"install") as install, \
             patch.object(lucy_service,"status",return_value={"installed":True,"loaded":True}):
            self.assertEqual(app.ensure_collector(self.call),"service")
        install.assert_not_called()

    def test_installed_but_not_loaded_service_is_reinstalled(self):
        """A plist on disk is not a working service: after a failed bootstrap or a manual bootout it is bootstrapped again."""
        import lucytop.plane.service as lucy_service
        down={"installed":True,"loaded":False}
        with patch.object(lucy_service,"install",return_value="Installed x") as install, \
             patch.object(lucy_service,"status",return_value=down):
            self.assertEqual(app.ensure_collector(self.call),"service")
        install.assert_called_once_with(app.timed_run)
        with patch.object(lucy_service,"install",return_value="Failed: wrote x but launchctl bootstrap failed"), \
             patch.object(lucy_service,"status",return_value=down):
            self.assertEqual(app.ensure_collector(self.call),"window")
        self.assertEqual([a for a in self.calls if a[0]=="new-window"],
                         [("new-window","-d","-P","-F","#{window_id}","-t","main:","-n","collector",*lucy_service.argv("all"))])

    def test_timed_out_launchctl_is_unknown_never_a_reinstall(self):
        """A hung launchctl print is not "not loaded": reinstalling would restart a working service."""
        import lucytop.plane.service as lucy_service
        unknown={"installed":True,"loaded":False,"unknown":True}
        with patch.object(lucy_service,"install") as install, patch.object(lucy_service,"status",return_value=unknown):
            self.assertEqual(app.ensure_collector(self.call),"window")   # nobody beats: the window keeps one alive
        install.assert_not_called()
        self.assertEqual([a for a in self.calls if a[0]=="new-window"],
                         [("new-window","-d","-P","-F","#{window_id}","-t","main:","-n","collector",*lucy_service.argv("all"))])
        self.calls.clear()
        def beating(*a,**k):
            self.beat("service")   # the service came up while launchctl hung
            return unknown
        with patch.object(lucy_service,"install") as install, patch.object(lucy_service,"status",beating):
            self.assertEqual(app.ensure_collector(self.call),"unknown")
        install.assert_not_called()
        self.assertFalse(any(a[0] in ("new-window","respawn-window") for a in self.calls))

    def test_status_marks_a_timed_out_call_unknown(self):
        import subprocess, lucytop.plane.service as lucy_service
        def hang(cmd,**kw):
            raise subprocess.TimeoutExpired(cmd,kw.get("timeout"))
        with patch.object(lucy_service.subprocess,"run",hang):
            got=lucy_service.timed_run(["launchctl","print","x"],capture_output=True,text=True)
        self.assertTrue(getattr(got,"timed_out",False))
        st=lucy_service.status(lambda *a,**k: got,platform="darwin")
        self.assertTrue(st["unknown"])
        self.assertFalse(st["loaded"])
        ok=lucy_service.status(lambda *a,**k: subprocess.CompletedProcess(a,0,"",""),platform="darwin")
        self.assertFalse(ok["unknown"])
        self.assertTrue(ok["loaded"])

    def test_failed_install_falls_back_to_window(self):
        import lucytop.plane.service as lucy_service
        with patch.object(lucy_service,"install",return_value="Failed: wrote x but launchctl bootstrap failed") as install, \
             patch.object(lucy_service,"status",return_value={"installed":False}):
            self.assertEqual(app.ensure_collector(self.call),"window")
        install.assert_called_once()
        made=[a for a in self.calls if a[0]=="new-window"]
        self.assertEqual(made,[("new-window","-d","-P","-F","#{window_id}","-t","main:","-n","collector",*lucy_service.argv("all"))])

    def test_ensure_collector_window_when_disabled(self):
        import lucytop.plane.service as lucy_service
        lucy_service.set_disabled(True)
        with patch.object(lucy_service,"install") as install:
            self.assertEqual(app.ensure_collector(self.call),"window")
            made=[a for a in self.calls if a[0]=="new-window"]
            self.assertEqual(made,[("new-window","-d","-P","-F","#{window_id}","-t","main:","-n","collector",*lucy_service.argv("all"))])
            self.windows="@1 LucyTop 0\n@2 collector 0"
            self.calls.clear()
            self.assertEqual(app.ensure_collector(self.call),"window")
            self.assertFalse(any(a[0] in ("new-window","respawn-window") for a in self.calls))
            self.windows="@1 LucyTop 0\n@2 collector 1"
            self.assertEqual(app.ensure_collector(self.call),"window")
            self.assertIn(("respawn-window","-t","@2"),self.calls)
        install.assert_not_called()

    def test_interactive_window_with_service(self):
        import lucytop.plane.service as lucy_service
        with patch.object(app.lucy_config,"get",lambda key,*a: ["workloads"] if key=="collector.interactive" else ORIG_GET(key,*a)), \
             patch.object(lucy_service,"status",return_value={"installed":True,"loaded":True}):
            self.assertEqual(app.ensure_collector(self.call),"service")
        made=[a for a in self.calls if a[0]=="new-window"]
        self.assertEqual(made,[("new-window","-d","-P","-F","#{window_id}","-t","main:","-n","collector-interactive",*lucy_service.argv("interactive"))])

    def test_scratch_socket_without_test_label_never_installs(self):
        import os, lucytop.plane.service as lucy_service
        os.environ.pop("LUCYTOP_COLLECTOR_LABEL",None)
        with patch.dict(os.environ,LUCYTOP_SOCKET="lucyscratch"), patch.object(lucy_service,"install") as install, \
             patch.object(lucy_service,"status",return_value={"installed":False}):
            self.assertEqual(app.ensure_collector(self.call),"window")
        install.assert_not_called()
        self.assertEqual([a for a in self.calls if a[0]=="new-window"],
                         [("new-window","-d","-P","-F","#{window_id}","-t","main:","-n","collector",*lucy_service.argv("all"))])
        with patch.dict(os.environ,LUCYTOP_SOCKET="lucyscratch",LUCYTOP_COLLECTOR_LABEL="io.lucytop.collector.test"), \
             patch.object(lucy_service,"install",return_value="Installed x") as install, \
             patch.object(lucy_service,"status",return_value={"installed":False}):
            self.assertEqual(app.ensure_collector(self.call),"service")
        install.assert_called_once()

    def test_lucytop_import_skips_the_control_panes(self):
        """--resize-main and every other start import lucytop; the Control panes (curses, settings, store) load lazily."""
        import os, subprocess, sys
        got=subprocess.run([sys.executable,"-c","import sys,lucytop.cli;print('lucytop.ui.control' in sys.modules)"],cwd=app.REPO,
                           capture_output=True,text=True,timeout=30,env=dict(os.environ))
        self.assertEqual(got.stdout.strip(),"False",got.stderr)

    def test_timed_run_has_timeout(self):
        import subprocess
        seen={}
        def run(cmd,**kw):
            seen.update(kw)
            raise subprocess.TimeoutExpired(cmd,kw["timeout"])
        with patch.object(app.subprocess,"run",run):
            got=app.timed_run(["launchctl","print","x"],capture_output=True,text=True)
        self.assertEqual(seen["timeout"],float(app.lucy_config.get("collector.call_timeout")))
        self.assertNotEqual(got.returncode,0)

    @pytest.mark.slow
    @pytest.mark.serial
    @pytest.mark.real_start_collector
    def test_main_page_calls_ensure_collector(self):
        import time
        opts={}
        ids=iter(["%10","%11","%12","%13","%14","%15","%16"])
        def call(*args):
            if args[0] in ("new-session","split-window"):
                return next(ids)
            if args[0]=="set-option" and "-p" not in args:
                opts[args[-2]]=args[-1]
            if args[0]=="show-options":
                return opts.get(args[-1],"")
            return ""
        order=[]
        class Slow:
            def __init__(self,cmd,**kw):
                order.append(("spawn",cmd,kw))
            def wait(self,*a,**k):
                time.sleep(5)
            communicate=wait
        with patch.object(app.shutil,"get_terminal_size",return_value=__import__("os").terminal_size((268,52))), \
             patch.object(app.shutil,"which",return_value="/bin/mock"), patch.object(app,"main_call",call), \
             patch("subprocess.run",return_value=CompletedProcess([],1,"","")), patch.object(app,"_spawn",Slow), \
             patch("os.execvp",lambda *a: order.append(("attach",))):
            began=time.monotonic()
            app.main_page()
            self.assertLess(time.monotonic()-began,2)
        self.assertEqual([o[0] for o in order],["spawn","spawn","attach"])
        cmd,kw=order[0][1],order[0][2]
        self.assertTrue(kw.get("start_new_session"))
        self.assertIn("ensure_collector",cmd[2])
        self.assertEqual(order[1][1][-1],"--control")
        self.assertTrue(order[1][2].get("start_new_session"))
        order.clear()
        listing="%1 0 LucyTop     F2"
        with patch.object(app,"main_call",lambda *a: listing if a[0]=="list-panes" else ""), \
             patch.object(app.lucy_config,"claude_cli",return_value="/x/claude"), patch.object(app,"_spawn",Slow):
            app.restore_main()
        self.assertEqual([o[0] for o in order],["spawn","spawn"])
        self.assertEqual(order[1][1][-1],"--control")


ORIG_GET=app.lucy_config.get


class ControlWindowTests(unittest.TestCase):
    TITLES={"settings":"Settings     F8","services":"Services & Tasks","prompts":"Context & Prompts","claude":"Lucy Claude · Control",
            "meta":"Command & Decisions"}

    def run_page(self,listing=""):
        calls=[]
        ids=iter(["%20","%21","%22","%23","%24"])
        def call(*args):
            calls.append(args)
            if args[0]=="list-windows":
                return "@1 LucyTop\n@7 Control" if listing else "@1 LucyTop"
            if args[0]=="list-panes":
                return listing
            if args[0] in ("new-window","split-window"):
                return next(ids)
            return ""
        with patch.object(app,"main_call",call):
            app.control_page()
        return calls

    def test_control_page_creates_window_and_three_panes(self):
        calls=self.run_page()
        new=[a for a in calls if a[0]=="new-window"]
        splits=[a for a in calls if a[0]=="split-window"]
        self.assertEqual(len(new),1)
        self.assertIn("main:",new[0][new[0].index("-t")+1])
        self.assertIn("Control",new[0])
        self.assertEqual(new[0][-4:],tuple(app.control_command("settings")))
        self.assertEqual(len(splits),4)
        self.assertEqual(splits[1][-4:],tuple(app.control_command("prompts")))
        self.assertIn("-h",splits[1])
        self.assertEqual(splits[1][splits[1].index("-l")+1],"58%")
        self.assertEqual(splits[2][-4:],tuple(app.control_command("services")))
        self.assertIn("-v",splits[2])
        self.assertEqual(splits[2][splits[2].index("-l")+1],"40%")
        # Meta Prompter under Context & Prompts, ui.control.meta_share of that column.
        self.assertEqual(splits[3][-4:],tuple(app.control_command("meta")))
        self.assertIn("-v",splits[3])
        self.assertEqual(splits[3][splits[3].index("-t")+1],"%22")
        self.assertEqual(splits[3][splits[3].index("-l")+1],"40%")
        for kind,pane in (("settings","%20"),("claude","%21"),("prompts","%22"),("services","%23"),("meta","%24")):
            self.assertIn(("set-option","-t","main","@lucy_ctl_"+kind,pane),calls)
            self.assertIn(("set-option","-p","-t",pane,"@lucy_title",self.TITLES[kind]),calls)
        self.assertEqual(app.control_command("services")[-2:],["--control-pane","services"])

    def test_control_layout_has_claude_column(self):
        with patch.object(app.lucy_config,"claude_cli",return_value="/x/claude"):
            calls=self.run_page()
            command=app.control_command("claude")
        self.assertEqual(command[-2:],["--launch","CC"])
        settings=next(a for a in calls if a[0]=="new-window")
        self.assertEqual(settings[-4:],tuple(app.control_command("settings")))
        split=next(a for a in calls if a[0]=="split-window" and a[-len(command):]==tuple(command))
        # The first split, from the whole Settings pane: a right-hand column across the full window height.
        self.assertIs(split,next(a for a in calls if a[0]=="split-window"))
        self.assertEqual(split[split.index("-t")+1],"%20")
        self.assertEqual(split[split.index("-c")+1],app.REPO)   # Claude Code scopes project and --resume by cwd
        self.assertIn("-h",split)
        self.assertEqual(split[split.index("-l")+1],"38%")
        self.assertIn(("set-option","-t","main","@lucy_ctl_claude","%21"),calls)
        self.assertIn(("set-option","-p","-t","%21","@lucy_title","Lucy Claude · Control"),calls)
        # The other three keep their arrangement in the remaining width.
        prompts=next(a for a in calls if a[0]=="split-window" and a[-1]=="prompts")
        self.assertEqual(prompts[prompts.index("-t")+1],"%20")
        with patch.object(app.lucy_config,"claude_cli",return_value=None):
            self.assertEqual(app.control_command("claude"),app.NO_CLAUDE)

    def test_heal_recreates_cc_by_title(self):
        three="\n".join(f"%{30+i} 0 {t}" for i,t in enumerate(list(self.TITLES.values())[:3]))
        four=three+"\n%34 0 Meta Prompter"
        # Only the column is missing: add it alone, keep the others (a leaf edit survives).
        with patch.object(app.lucy_config,"claude_cli",return_value="/x/claude"):
            calls=self.run_page(four)
            command=app.control_command("claude")
        self.assertFalse(any(a[0] in ("new-window","kill-window","kill-pane","respawn-pane") for a in calls))
        splits=[a for a in calls if a[0]=="split-window"]
        self.assertEqual(len(splits),1)
        split=splits[0]
        self.assertEqual(split[-len(command):],tuple(command))
        for flag in ("-d","-f","-h"):
            self.assertIn(flag,split)
        self.assertEqual(split[split.index("-l")+1],"38%")
        self.assertEqual(split[split.index("-c")+1],app.REPO)
        self.assertEqual(split[split.index("-t")+1],"%30")   # the Settings pane, found by its title
        self.assertIn(("set-option","-t","main","@lucy_ctl_claude","%20"),calls)
        self.assertIn(("set-option","-p","-t","%20","@lucy_title","Lucy Claude · Control"),calls)
        for kind,pane in (("settings","%30"),("services","%31"),("prompts","%32")):
            self.assertIn(("set-option","-t","main","@lucy_ctl_"+kind,pane),calls)
        # A viewer missing still rebuilds the window, with the column.
        calls=self.run_page("%30 0 Settings     F8\n%33 0 Lucy Claude · Control")
        self.assertIn(("kill-window","-t","@7"),calls)
        self.assertEqual([a[0] for a in calls].count("new-window"),1)
        self.assertTrue(any(a[0]=="set-option" and a[-2:]==("@lucy_title","Lucy Claude · Control") for a in calls))
        # A dead column is respawned in place, in the repo.
        dead=four+"\n%33 1 Lucy Claude · Control"
        with patch.object(app.lucy_config,"claude_cli",return_value="/x/claude"):
            calls=self.run_page(dead)
        self.assertFalse(any(a[0] in ("new-window","split-window","kill-window") for a in calls))
        self.assertIn(("set-option","-t","main","@lucy_ctl_claude","%33"),calls)
        self.assertEqual([a for a in calls if a[0]=="respawn-pane"],[("respawn-pane","-t","%33","-c",app.REPO,*command)])

    def test_control_page_idempotent(self):
        listing="\n".join(f"%{30+i} 0 {t}" for i,t in enumerate(self.TITLES.values()))
        calls=self.run_page(listing)
        self.assertFalse(any(a[0] in ("new-window","split-window","kill-pane","respawn-pane") for a in calls))

    def fake_tmux(self,windows,delay=0.0):
        """A tiny tmux: windows is [(id, name)]; new-window appends one. delay widens the list-then-create race."""
        import itertools, time
        ids=itertools.count(40)
        calls=[]
        def call(*args):
            calls.append(args)
            if args[0]=="list-windows":
                time.sleep(delay)
                return "\n".join(f"{w} {n}" for w,n in windows)
            if args[0]=="list-panes":
                target=args[args.index("-t")+1]
                if target=="main:Control" and sum(n=="Control" for _,n in windows)!=1:
                    raise RuntimeError("tmux list-panes — ambiguous or missing window")
                return ""
            if args[0]=="new-window":
                windows.append((f"@{next(ids)}",args[args.index("-n")+1]))
                time.sleep(delay)
                return f"%{next(ids)}"
            if args[0]=="kill-window":
                target=args[args.index("-t")+1]
                windows[:]=[w for w in windows if w[0]!=target and not (target=="main:Control" and w[1]=="Control")]
            return f"%{next(ids)}" if args[0]=="split-window" else ""
        return call,calls

    def test_concurrent_control_page_makes_one_window(self):
        import threading
        windows=[("@1","LucyTop")]
        call,calls=self.fake_tmux(windows,.05)
        with patch.object(app,"main_call",call):
            runs=[threading.Thread(target=app.control_page) for _ in range(3)]
            for t in runs:
                t.start()
            for t in runs:
                t.join(10)
        self.assertEqual([n for _,n in windows].count("Control"),1)

    def test_concurrent_collector_window_makes_one_window(self):
        import threading
        windows=[("@1","LucyTop","0")]
        calls=[]
        def call(*args):
            calls.append(args)
            if args[0]=="list-windows":
                time.sleep(.05)
                return "\n".join(" ".join(w) for w in windows)
            if args[0]=="new-window":
                time.sleep(.05)
                windows.append((f"@{len(windows)+1}",args[args.index("-n")+1],"0"))
                return windows[-1][0]
            if args[0]=="kill-window":
                windows[:]=[w for w in windows if w[0]!=args[-1]]
            return ""
        runs=[threading.Thread(target=app.collector_window,args=(call,"all")) for _ in range(3)]
        for t in runs:
            t.start()
        for t in runs:
            t.join(10)
        self.assertEqual([n for _,n,_ in windows].count("collector"),1)
        windows.append(("@9","collector","1"))
        app.collector_window(call,"all")
        self.assertEqual([n for _,n,_ in windows].count("collector"),1)
        self.assertIn(("kill-window","-t","@9"),calls)

    def test_extra_control_windows_are_killed_by_id(self):
        windows=[("@1","LucyTop"),("@5","Control"),("@6","Control")]
        call,calls=self.fake_tmux(windows)
        with patch.object(app,"main_call",call):
            app.control_page()
        self.assertEqual([n for _,n in windows].count("Control"),1)
        self.assertIn(("kill-window","-t","@6"),calls)
        self.assertFalse(any(a[0]=="list-panes" and "main:Control" in a for a in calls))

    def test_f8_binding_and_status_button(self):
        calls=[]
        with patch.object(app,"main_call",lambda *a:calls.append(a) or "%1"):
            app.bind_control()
        bind=next(a for a in calls if a[:3]==("bind-key","-n","F8"))[-1]
        self.assertTrue(bind.startswith("if-shell -F '#{N/w:Control}' 'select-window -t main:Control ;"))
        # Self-heal runs in the background only; no synchronous shell in the key binding (run-shell -C runs a tmux command).
        self.assertEqual(bind.count("run-shell")-bind.count("run-shell -C"),1)
        self.assertIn("run-shell -b",bind)
        self.assertIn("--control --select",bind)
        with patch.object(app,"main_call",lambda *a:calls.append(a) or "%1"):
            app.bottom_bar(True)
        self.assertTrue(any(a[0]=="set-option" and "F8 Lucy Control" in a[-1] for a in calls))
        mouse=next(a for a in calls if a[:3]==("bind-key","-n","MouseDown1Status"))[-1]
        self.assertIn("main:Control",mouse)
        self.assertEqual(mouse.count("--control --select"),1)
        self.assertNotIn("run-shell '",mouse.replace("run-shell -b",""))

    def test_restore_main_keeps_control_window(self):
        calls=[]
        def call(*args):
            calls.append(args)
            if args[0]=="list-panes":
                return "%1 0 LucyTop     F2\n%2 0 Connections     F3\n%3 0 Lucy Claude     F4"
            if args[0]=="show-options":
                return {"@lucy_Home":"%1","@lucy_T":"%2","@lucy_C":"%3"}.get(args[-1],"")
            return ""
        with patch.object(app,"main_call",call), patch.object(app,"start_control") as start, \
             patch.object(app.lucy_config,"claude_cli",return_value="/x/claude"):
            app.restore_main()
        # restore_main only asks for the creation (idempotent) and never touches Control itself.
        start.assert_called_once_with()
        self.assertFalse(any(a[0] in ("new-window","kill-window","swap-window","move-window") for a in calls))
        self.assertFalse(any("Control" in " ".join(a) or "ctl" in " ".join(a) for a in calls))
        self.assertEqual([a[a.index("-t")+1] for a in calls if a[0]=="list-panes"],["main:LucyTop"])

    def test_start_control_spawns_detached_and_page_recreates_missing_window(self):
        spawned=[]
        with patch.object(app,"_spawn",lambda *a,**k:spawned.append((a,k))):
            app.start_control()
        self.assertEqual(spawned[0][0][0][-1],"--control")
        self.assertTrue(spawned[0][1]["start_new_session"])
        calls=[]
        ids=iter(["%20","%21","%22","%23","%24"])
        def call(*args):
            calls.append(args)
            if args[0]=="list-panes":
                raise RuntimeError("tmux list-panes — can't find window: Control")
            return next(ids) if args[0] in ("new-window","split-window") else ""
        with patch.object(app,"main_call",call):
            app.control_page()
        self.assertEqual([a[0] for a in calls].count("new-window"),1)
        self.assertEqual([a[0] for a in calls].count("kill-window"),0)

    def test_prompts_share_is_clamped(self):
        for value,expect in ((0.9,"80%"),(0.05,"20%"),("junk","58%"),(0.3,"30%")):
            calls=[]
            def call(*args):
                calls.append(args)
                if args[0]=="list-panes":
                    return ""
                return "%2" if args[0] in ("new-window","split-window") else ""
            with patch.object(app,"main_call",call), patch.object(app.lucy_config,"get",lambda k,*a,v=value: v if k=="ui.control.prompts_share" else ORIG_GET(k,*a)):
                app.control_page()
            split=next(a for a in calls if a[0]=="split-window" and a[-1]=="prompts")
            self.assertEqual(split[split.index("-l")+1],expect)

    def test_heal_adds_meta_alone(self):
        three="\n".join(f"%{30+i} 0 {t}" for i,t in enumerate(list(self.TITLES.values())[:3]))
        # Only Meta Prompter is missing (a window from before it): split it under Context & Prompts, nothing else.
        calls=self.run_page(three+"\n%33 0 Lucy Claude · Control")
        self.assertFalse(any(a[0] in ("new-window","kill-window","kill-pane","respawn-pane") for a in calls))
        split,=[a for a in calls if a[0]=="split-window"]
        self.assertEqual(split[-4:],tuple(app.control_command("meta")))
        self.assertIn("-v",split)
        self.assertNotIn("-f",split)
        self.assertEqual(split[split.index("-t")+1],"%32")
        self.assertEqual(split[split.index("-l")+1],"40%")
        self.assertIn(("set-option","-t","main","@lucy_ctl_meta","%20"),calls)
        self.assertIn(("set-option","-p","-t","%20","@lucy_title","Command & Decisions"),calls)
        # Meta Prompter and the column both missing: both added, the column first, still no window kill.
        with patch.object(app.lucy_config,"claude_cli",return_value="/x/claude"):
            calls=self.run_page(three)
            command=app.control_command("claude")
        self.assertFalse(any(a[0] in ("new-window","kill-window","kill-pane","respawn-pane") for a in calls))
        column,meta=[a for a in calls if a[0]=="split-window"]
        self.assertEqual(column[-len(command):],tuple(command))
        self.assertIn("-f",column)
        self.assertEqual(meta[-4:],tuple(app.control_command("meta")))
        self.assertEqual(meta[meta.index("-t")+1],"%32")
        # A dead Meta Prompter is respawned in place.
        calls=self.run_page(three+"\n%33 0 Lucy Claude · Control\n%34 1 Meta Prompter")
        self.assertEqual([a for a in calls if a[0]=="respawn-pane"],[("respawn-pane","-t","%34",*app.control_command("meta"))])
        self.assertEqual(app.control_command("meta")[-2:],["--control-pane","meta"])

    def test_meta_pane_retitled_not_restarted(self):
        three="\n".join(f"%{30+i} 0 {t}" for i,t in enumerate(list(self.TITLES.values())[:3]))
        # An older window: the pane under Context & Prompts still has its old title. Found by it, kept, retitled.
        calls=self.run_page(three+"\n%33 0 Lucy Claude · Control\n%34 0 Meta Prompter")
        self.assertFalse(any(a[0] in ("new-window","split-window","kill-window","kill-pane","respawn-pane") for a in calls))
        self.assertIn(("set-option","-t","main","@lucy_ctl_meta","%34"),calls)
        self.assertIn(("set-option","-p","-t","%34","@lucy_title","Command & Decisions"),calls)
        self.assertEqual(app.control_titles()["meta"],"Command & Decisions")
        # Already retitled: nothing to retitle, still one pane.
        calls=self.run_page(three+"\n%33 0 Lucy Claude · Control\n%34 0 Command & Decisions")
        self.assertFalse(any(a[0] in ("split-window","respawn-pane") or a[-2:-1]==("@lucy_title",) for a in calls))

    def test_f8_opens_on_decisions_when_open(self):
        bind=app.control_action()
        branch=shlex.split(bind)[3]   # if-shell -F '#{N/w:Control}' <this> <heal>
        self.assertTrue(branch.startswith("select-window -t main:Control"))
        self.assertIn("if-shell -F '#{@lucy_decisions}'",branch)
        self.assertIn('run-shell -C "select-pane -t #{@lucy_ctl_meta}"',branch)
        # The heal path (--control --select) does the same once the window exists.
        for marks,expect in (("⚖ 2",True),("",False)):
            calls=[]
            def call(*args):
                calls.append(args)
                if args[0]=="show-options":
                    return {"@lucy_decisions":marks,"@lucy_ctl_meta":"%24"}.get(args[-1],"")
                return ""
            with patch.object(app,"main_call",call):
                app.select_control()
            self.assertEqual(calls[0],("select-window","-t","main:Control"))
            self.assertEqual(("select-pane","-t","%24") in calls,expect)

    def test_meta_share_is_clamped(self):
        for value,expect in ((0.9,"80%"),(0.05,"20%"),("junk","40%"),(0.3,"30%")):
            calls=[]
            def call(*args):
                calls.append(args)
                if args[0]=="list-panes":
                    return ""
                return "%2" if args[0] in ("new-window","split-window") else ""
            with patch.object(app,"main_call",call), patch.object(app.lucy_config,"get",lambda k,*a,v=value: v if k=="ui.control.meta_share" else ORIG_GET(k,*a)):
                app.control_page()
            split=next(a for a in calls if a[0]=="split-window" and a[-1]=="meta")
            self.assertEqual(split[split.index("-l")+1],expect)

    def test_control_back_never_raises(self):
        with patch.object(app,"main_call",side_effect=RuntimeError("gone")):
            app.control_back()


class ControlViewTests(unittest.TestCase):
    class Screen:
        def __init__(s): s.text=[]; s.draws=0
        def erase(s): pass
        def getmaxyx(s): return (10,40)
        def addnstr(s,y,x,t,n,*a): s.text.append(t)
        def refresh(s): s.draws+=1
        def timeout(s,ms): pass

    class Stop(Exception):
        pass

    def drive(self,keys,back):
        import lucytop.ui.control as lucy_control
        it=iter(keys)
        def read(screen):
            try:
                return next(it)
            except StopIteration:
                raise self.Stop
        screen=self.Screen()
        with patch.object(lucy_control.curses,"curs_set",create=True):
            with self.assertRaises(self.Stop):
                lucy_control.view(screen,"settings",read,back)
        return screen

    def test_view_draws_title_and_keeps_running_on_back(self):
        import lucytop.ui.control as lucy_control
        back=[]
        screen=self.drive([lucy_control.curses.KEY_RESIZE,"x","q","\x1b",lucy_control.curses.KEY_F2],lambda:back.append(1))
        self.assertTrue(any("Settings" in t for t in screen.text))
        # The pane process stays alive after each back key (the loop kept reading until the sentinel).
        self.assertEqual(back,[1,1,1])

    def test_view_redraws_only_on_key_or_resize(self):
        import lucytop.ui.control as lucy_control
        import curses
        screen=self.drive([curses.error(),None,curses.error(),"x"],None) if False else None
        class Quiet(lucy_control.Control):
            def __init__(me): super().__init__("services")
            def tick(me): return False
        it=iter([None,"x"])
        def read(scr):
            try:
                key=next(it)
            except StopIteration:
                raise self.Stop
            if key is None:
                raise curses.error()
            return key
        screen=self.Screen()
        with patch.object(lucy_control.curses,"curs_set",create=True):
            with self.assertRaises(self.Stop):
                lucy_control.view(screen,"services",read,None,Quiet())
        self.assertEqual(screen.draws,2)

    def test_back_errors_are_swallowed(self):
        def boom():
            raise RuntimeError("x")
        self.drive(["q"],boom)
