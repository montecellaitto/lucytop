import unittest
from unittest.mock import patch
from subprocess import CompletedProcess
import lucytop as app


class MainPageTests(unittest.TestCase):
    def test_create_then_attach(self):
        opts = {}
        calls = []
        ids = iter(["%10","%11","%12","%13","%14","%15","%16"])
        def call(*args):
            calls.append(args)
            if args[0] in ("new-session","split-window"):
                return next(ids)
            if args[0]=="set-option":
                opts[args[-2]]=args[-1]
            if args[0]=="show-options":
                return opts.get(args[-1],"")
            return ""
        with patch.object(app.shutil,"get_terminal_size",return_value=__import__("os").terminal_size((268,52))), patch.object(app.shutil,"which",return_value="/bin/mock"), patch.object(app,"main_call",call), patch("subprocess.run") as run, patch("os.execvp") as attach:
            for code in (1,0):
                run.return_value=CompletedProcess([],code,"","")
                app.main_page()
            self.assertEqual(attach.call_count,2)
            splits=[a for a in calls if a[0]=="split-window"]
            self.assertEqual(len(splits),6)
            self.assertIn("lazy_header.py",str(splits[5]))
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
            self.assertIn("--connections-pane",splits[0])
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

    def test_repair_missing_and_dead(self):
        calls=[]
        def call(*args):
            calls.append(args)
            if args[0]=="list-panes":
                return "%1 0 LucyTop F2\n%2 1 Terminal F3\n%4 0 Lazy Terminal F5\n%5 0 System F6"
            if args[0]=="show-options":
                return "%99" if args[-1]=="@lucy_C" else ""
            if args[0]=="split-window":
                return "%6"
            return ""
        with patch.object(app,"main_call",call):
            self.assertEqual(app.restore_main(),"%1")
        self.assertEqual([a[2] for a in calls if a[0]=="respawn-pane"],["%2"])
        self.assertIn("--connections-pane",str([a for a in calls if a[0]=="respawn-pane"]))
        self.assertIn(("set-option","-p","-t","%2","@lucy_title",app.CONNECTIONS_TITLE),calls)
        self.assertIn(("set-option","-t","main","@lucy_C","%6"),calls)
        self.assertFalse(any(a[0]=="kill-session" for a in calls))

    def test_live_terminal_becomes_connections_only_when_idle(self):
        for current,replaced in (("zsh",True),("-zsh",True),("vim",False)):
            calls=[]
            def call(*args):
                calls.append(args)
                if args[0]=="list-panes":
                    return "%1 0 LucyTop     F2\n%2 0 Terminal     F3\n%3 0 Claude Code     F4"
                if args[0]=="display-message":
                    return current if "pane_current_command" in args[-1] else "0"
                return ""
            with patch.object(app,"main_call",call):
                app.restore_main()
            respawns=[a for a in calls if a[0]=="respawn-pane"]
            self.assertEqual(bool(respawns),replaced,current)
            if replaced:
                self.assertEqual(respawns[0][:4],("respawn-pane","-k","-t","%2"))
                self.assertIn("--connections-pane",respawns[0][-1])
            self.assertFalse(any(a[0]=="split-window" for a in calls))

    def test_window_resize_preserves_column(self):
        for width,height in [(268,52),(138,35),(80,24),(230,60)]:
            info=f"{width}|{height-1}|0|%3|%4|%1|%5|%6"
            with patch.object(app,"main_call",side_effect=[info,"",""]) as call:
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
