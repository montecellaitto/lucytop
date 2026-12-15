import time
import shlex
import unittest
import pytest
from unittest.mock import patch
from subprocess import CompletedProcess
import lucytop.cli as app
from tests.ui.helpers import fake_tmux


class LayoutTmux:
    """A small stateful tmux for the layout code: windows and panes (window, dead, title, start), session options and
    every call recorded. split-window/new-window/new-session make panes; kill-pane removes; display-message answers the
    formats the layout reads."""
    def __init__(self, panes=(), options=None, size=(200, 50)):
        self.ids = iter(range(20, 999))
        self.panes = {}
        for pane, window, dead, title in panes:
            self.panes[pane] = {"window": window, "dead": dead, "title": title, "start": ""}
        self.options = dict(options or {})
        self.size, self.calls = size, []
        self.windows = {p["window"] for p in self.panes.values()}

    def new(self, window, argv):
        pane = f"%{next(self.ids)}"
        self.panes[pane] = {"window": window, "dead": "0", "title": "", "start": " ".join(argv)}
        self.windows.add(window)
        return pane

    def window_of(self, target):
        if target in self.panes:
            return self.panes[target]["window"]
        if target.startswith("@"):
            return target[1:]
        return target.split(":", 1)[1] if target.startswith("main:") else "LucyTop"

    def __call__(self, *args):
        self.calls.append(args)
        op = args[0]
        t = args[args.index("-t")+1] if "-t" in args else None
        if op == "list-windows":
            return "\n".join(f"@{w} {w}" for w in sorted(self.windows))
        if op == "list-panes":
            window = self.window_of(t)
            if window not in self.windows:
                raise RuntimeError("tmux list-panes — can't find window")
            return "\n".join(f"{p} {v['dead']} {v['title']}" for p, v in self.panes.items() if v["window"] == window)
        if op == "show-options":
            if "-p" in args[1] or "-pqv" in args:
                return self.panes.get(t, {}).get("title", "")
            return self.options.get(args[-1], "")
        if op == "set-option":
            if "-p" in args:
                self.panes[t]["title"] = args[-1] if args[-2] == "@lucy_title" else self.panes[t]["title"]
            elif t == "main" and len(args) == 5:
                self.options[args[3]] = args[4]
            return ""
        if op == "display-message":
            fmt = args[-1]
            if t in self.panes or t.startswith(("main", "@")):
                window = self.window_of(t)
                if t in self.panes:
                    fmt = fmt.replace("#{pane_dead}", self.panes[t]["dead"]).replace("#{pane_start_command}", self.panes[t]["start"])
                return (fmt.replace("#{window_name}", window).replace("#{window_zoomed_flag}", "0")
                        .replace("#{window_width}", str(self.size[0])).replace("#{window_height}", str(self.size[1]))
                        .replace("#{pane_left}", "0").replace("#{pane_width}", "100").replace("#{pane_id}", t))
            raise RuntimeError("tmux display-message — can't find pane")
        if op == "new-session":
            return self.new(args[args.index("-n")+1], args[args.index("-y")+2:])
        if op == "new-window":
            return self.new(args[args.index("-n")+1], [])
        if op == "split-window":
            return self.new(self.window_of(t), args[args.index("-t")+2:])
        if op == "kill-pane":
            self.panes.pop(t, None)
        if op == "kill-window":
            self.windows.discard(self.window_of(t))
            self.panes = {p: v for p, v in self.panes.items() if v["window"] != self.window_of(t)}
        if op == "respawn-pane":
            self.panes[t]["dead"] = "0"
        return ""

    def ops(self, op):
        return [a for a in self.calls if a[0] == op]

    def target(self, op):
        return [a[a.index("-t")+1] for a in self.ops(op)]


LUCY = "Lucy Claude     F4"
OLD = [("%1", "LucyTop", "0", "Dashboard     F2"), ("%2", "LucyTop", "0", "Connections     F3"), ("%3", "LucyTop", "0", LUCY),
       ("%4", "LucyTop", "0", "Lazy Terminal     F5"), ("%5", "LucyTop", "0", "Rail     F6"), ("%7", "LucyTop", "0", "Logs     F7"),
       ("%8", "LucyTop", "0", "Lazy   ·   F5"), ("%9", "LucyTop", "0", "Activity Feed")]
OLD_IDS = {"@lucy_Home": "%1", "@lucy_T": "%2", "@lucy_C": "%3", "@lucy_B": "%4", "@lucy_Rail": "%5", "@lucy_Logs": "%7",
           "@lucy_header": "%8", "@lucy_feed": "%9"}
NEW = [("%1", "LucyTop", "0", "Home     F2"), ("%3", "LucyTop", "0", LUCY), ("%4", "LucyTop", "0", "Lazy Terminal     F5")]
NEW_IDS = {"@lucy_Home": "%1", "@lucy_T": "%1", "@lucy_C": "%3", "@lucy_B": "%4", "@lucy_Rail": "%1", "@lucy_Logs": "%1"}


class MainPageTests(unittest.TestCase):
    def restore(self, panes, options=None):
        t = LayoutTmux(panes, options)
        with patch.object(app, "main_call", t), patch.object(app, "start_collector"), patch.object(app, "start_control"), \
             patch.object(app.lucy_config, "claude_cli", return_value="/x/claude"):
            home = app.restore_main()
        return home, t

    def test_create_then_attach(self):
        t = LayoutTmux()
        with patch.object(app.shutil, "get_terminal_size", return_value=__import__("os").terminal_size((268, 52))), \
             patch.object(app.shutil, "which", return_value="/bin/mock"), patch.object(app, "main_call", t), \
             patch.object(app, "start_collector"), patch.object(app, "start_control"), \
             patch.object(app.lucy_statusline, "refresh_soon"), patch("subprocess.run") as run, patch("os.execvp") as attach:
            run.return_value = CompletedProcess([], 1, "", "")
            app.main_page()
            created = len(t.calls)
            session, = t.ops("new-session")
            self.assertEqual(session[-1], "--home")
            root = t.options["@lucy_Home"]
            lucy, lazy = t.ops("split-window")
            self.assertEqual(lucy[-2:], ("--launch", "C"))
            for flag in ("-f", "-h"):
                self.assertIn(flag, lucy)                       # the AI column: full height, on the right
            self.assertEqual(lucy[lucy.index("-c")+1], app.REPO)
            self.assertEqual(lucy[lucy.index("-l")+1], str(app.home_geometry(268, 52)[0]))
            self.assertIn("--lazy", lazy)
            self.assertIn("-v", lazy)
            self.assertNotIn("-f", lazy)                        # Lazy under the grid, beside the AI column
            self.assertEqual(lazy[lazy.index("-t")+1], root)
            for key in ("T", "Rail", "Logs"):
                self.assertEqual(t.options["@lucy_"+key], root)   # old keys: aliases of the grid
            self.assertEqual(t.panes[root]["title"], app.HOME_TITLE)
            self.assertEqual(t.panes[t.options["@lucy_C"]]["title"], LUCY)
            run.return_value = CompletedProcess([], 0, "", "")
            app.main_page()                                      # reattach: nothing added, Lucy and Lazy kept
            self.assertEqual(attach.call_count, 2)
            again = t.calls[created:]
            self.assertFalse([a for a in again if a[0] in ("split-window", "new-session", "kill-pane")])
            self.assertEqual([a[a.index("-t")+1] for a in again if a[0] == "respawn-pane"], [root])   # the grid only
            binds = {a[2]: a[-1] for a in t.ops("bind-key")}
            for key in ("F1", "F2", "F3", "F4", "F5", "F6", "F7", "F8", "F9", "F12"):
                self.assertIn(key, binds)

    def test_sizing_and_global_bar(self):
        """The AI column and the grid keep their minimums at every size; Lazy goes under the grid at every size (never a
        full-height column of its own: that is the AI column's), its split the size home_geometry gives; the bar."""
        for width, height in [(80, 24), (140, 36), (180, 42), (268, 52)]:
            t = LayoutTmux([("%1", "LucyTop", "0", app.HOME_TITLE)], {"@lucy_Home": "%1"}, (width, height))
            with patch.object(app, "main_call", t):
                app.add_lazy(width, height)
            split, = t.ops("split-window")
            self.assertIn("-v", split)
            self.assertNotIn("-f", split)
            self.assertEqual(split[split.index("-l")+1], str(app.home_geometry(width, height)[1]))
            self.assertNotIn("-Z", str(t.calls))
        for width, height in [(80, 24), (138, 35), (150, 44), (222, 44), (260, 64)]:
            ai, rows = app.home_geometry(width, height)
            self.assertGreaterEqual(ai, min(app.lucy_config.get("ui.layout.ai_min"), width))
            self.assertLessEqual(ai, 100)
            self.assertGreaterEqual(height-rows-1, min(app.lucy_config.get("ui.layout.grid_min_rows"), height-rows-1))
        with patch.object(app, 'main_call', return_value='%1') as call:
            app.bottom_bar(True)
            args = [c.args for c in call.call_args_list]
            self.assertIn(('set-option', '-t', 'main', 'status-position', 'bottom'), args)
            self.assertIn('MouseDown1Status', args[-1])

    def test_repair_missing_and_dead(self):
        # The grid dead, Lazy dead, Lucy gone (her saved id names nothing): the grid and Lazy respawned, Lucy re-made.
        home, t = self.restore([("%1", "LucyTop", "1", app.HOME_TITLE), ("%4", "LucyTop", "1", "Lazy Terminal     F5")],
                               {"@lucy_Home": "%1", "@lucy_B": "%4", "@lucy_C": "%99"})
        self.assertEqual(home, "%1")
        respawns = {a[a.index("-t")+1]: a for a in t.ops("respawn-pane")}
        self.assertEqual(sorted(respawns), ["%1", "%4"])
        self.assertIn("-k", respawns["%1"])
        self.assertEqual(respawns["%1"][-1], "--home")
        self.assertNotIn("-k", respawns["%4"])               # a dead Lazy restarts; a live one never does
        split, = t.ops("split-window")
        self.assertEqual(split[-2:], ("--launch", "C"))
        for flag in ("-f", "-h"):
            self.assertIn(flag, split)
        self.assertEqual(split[split.index("-c")+1], app.REPO)
        self.assertEqual(t.panes[t.options["@lucy_C"]]["title"], LUCY)
        self.assertFalse(t.ops("kill-session"))

    def test_restore_upgrades_old_layouts_once(self):
        """Today's layout, upgraded in place on reattach: the Dashboard pane becomes the grid, Rail, Connections and Logs
        close after it, Lucy and Lazy are never restarted (B19: Lazy's banner and feed stay with ui.lazy.companions on and
        close with it off); panes are found by their old titles without saved ids too; once upgraded, nothing more
        happens."""
        for on in (True, False):
            with patch.object(app.lucy_config, "get", side_effect=lambda k, g=app.lucy_config.get: on if k == "ui.lazy.companions" else g(k)):
                for ids in (OLD_IDS, None):
                    _, t = self.restore(OLD, ids)
                    self.assertEqual(sorted(t.target("kill-pane")), ["%2", "%5", "%7"]+([] if on else ["%8", "%9"]))
                    self.assertFalse({"%3", "%4", "%8", "%9"} & set(t.target("respawn-pane")))
                    self.assertEqual((t.options["@lucy_Home"], t.options["@lucy_C"], t.options["@lucy_B"]), ("%1", "%3", "%4"))
                    self.assertEqual(("set-option", "-u", "-t", "main", "@lucy_feed") in t.calls, not on)
        home, t = self.restore(OLD, OLD_IDS)
        self.assertEqual(home, "%1")
        self.assertEqual(t.target("respawn-pane"), ["%1"])
        grid = t.calls.index(t.ops("respawn-pane")[0])
        self.assertEqual(t.ops("respawn-pane")[0][-1], "--home")
        self.assertEqual(sorted(t.target("kill-pane")), ["%2", "%5", "%7", "%8", "%9"])   # ui.lazy.companions off: banner, feed
        self.assertTrue(all(t.calls.index(k) > grid for k in t.ops("kill-pane") if k[-1] not in ("%8", "%9")))
        self.assertEqual(t.panes["%1"]["title"], app.HOME_TITLE)
        for key in ("T", "Rail", "Logs"):
            self.assertEqual(t.options["@lucy_"+key], "%1")
        self.assertEqual(t.options["@lucy_upgraded"], "1")
        self.assertEqual(set(t.panes), {"%1", "%3", "%4"})
        # F4 still plain Claude Code (an older layout): replaced once; the saved conversation resumes.
        _, t2 = self.restore([*NEW[:1], ("%3", "LucyTop", "0", "Claude Code     F4"), NEW[2]], NEW_IDS)
        lucy, = [a for a in t2.ops("respawn-pane") if "%3" in a]
        self.assertIn("-k", lucy)
        self.assertEqual(lucy[-2:], ("--launch", "C"))
        # The new layout: no kill, no split, Lucy and Lazy untouched.
        _, t3 = self.restore(NEW, NEW_IDS)
        self.assertFalse(t3.ops("kill-pane") or t3.ops("split-window"))
        self.assertEqual(t3.target("respawn-pane"), ["%1"])
        self.assertEqual(t3.options["@lucy_upgraded"], "0")

    def test_restore_finds_panes_by_title(self):
        _, t = self.restore(NEW)
        self.assertEqual((t.options["@lucy_C"], t.options["@lucy_B"], t.options["@lucy_Home"]), ("%3", "%4", "%1"))
        self.assertNotIn("%3", t.target("respawn-pane"))

    def test_restore_keeps_live_persistent(self):
        _, t = self.restore([NEW[0], ("%3", "LucyTop", "1", LUCY), NEW[2]], NEW_IDS)
        lucy, = [a for a in t.ops("respawn-pane") if "%3" in a]
        self.assertNotIn("-k", lucy)
        self.assertEqual(lucy[-2:], ("--launch", "C"))

    def test_restore_respawns_nonpersistent_live(self):
        _, t = self.restore(NEW, NEW_IDS)
        self.assertEqual(t.target("respawn-pane"), ["%1"])   # the grid is a viewer: fresh at each reattach
        with patch.object(app.lucy_panes, "persistent", return_value=True):
            _, t = self.restore(NEW, NEW_IDS)
        self.assertEqual(t.ops("respawn-pane"), [])

    def test_restore_retitles_old_dashboard_and_logs(self):
        # The owner's older titles (2ff139b): "LucyTop     F2" and "System Logs     F7" are upgraded like the newer ones.
        old = [("%1", "LucyTop", "0", "LucyTop     F2"), ("%3", "LucyTop", "0", LUCY), ("%7", "LucyTop", "0", "System Logs     F7"),
               ("%5", "LucyTop", "0", "System   F6")]
        home, t = self.restore(old, {"@lucy_Home": "%1", "@lucy_C": "%3", "@lucy_Logs": "%7", "@lucy_Rail": "%5"})
        self.assertEqual(home, "%1")
        self.assertEqual(t.panes["%1"]["title"], app.HOME_TITLE)
        self.assertEqual(sorted(t.target("kill-pane")), ["%5", "%7"])

    def test_restore_retitles_old_rail_in_place(self):
        """The Rail is a tile now: its pane closes after the grid is up, even when persistent; no new pane is made."""
        old = [("%1", "LucyTop", "0", "Dashboard     F2"), ("%3", "LucyTop", "0", LUCY), ("%5", "LucyTop", "0", "Rail     F6")]
        with patch.object(app.lucy_panes, "persistent", return_value=True):
            _, t = self.restore(old, {"@lucy_Home": "%1", "@lucy_C": "%3", "@lucy_Rail": "%5"})
        self.assertEqual(t.target("kill-pane"), ["%5"])
        self.assertEqual(t.target("respawn-pane"), ["%1"])   # the Dashboard pane becomes the grid in place
        self.assertFalse(t.ops("split-window"))

    def test_restore_new_titles_are_stable(self):
        with patch.object(app.lucy_panes, "persistent", return_value=True):
            _, t = self.restore(NEW, NEW_IDS)
        self.assertEqual(t.ops("respawn-pane"), [])
        retitled = [a for a in t.ops("set-option") if "@lucy_title" in a and t.panes[a[3]]["title"] != a[-1]]
        self.assertEqual(retitled, [])
        self.assertEqual({p: v["title"] for p, v in t.panes.items()}, {p: title for p, _, _, title in NEW})

    def test_restore_t_never_adopts_a_logs_pane(self):
        for title in ("System Logs     F7", "Logs     F7"):
            _, t = self.restore([("%1", "LucyTop", "0", "Dashboard     F2"), ("%7", "LucyTop", "0", title)], {"@lucy_T": "%7"})
            self.assertEqual(t.options["@lucy_T"], "%1")       # an alias of the grid, never another pane
            self.assertEqual(t.target("kill-pane"), ["%7"])

    def test_restore_keeps_a_swapped_voice(self):
        """Luke in Home's column and Lucy in Lucy Control's (F9 on Home): a reattach keeps both where they are."""
        panes = [NEW[0], ("%6", "LucyTop", "0", "Luke · advises"), NEW[2], ("%3", "Control", "0", LUCY)]
        _, t = self.restore(panes, {**NEW_IDS, "@lucy_ctl_claude": "%6"})
        self.assertFalse(t.ops("split-window") or t.ops("kill-pane"))
        self.assertEqual(t.options["@lucy_C"], "%3")
        self.assertEqual(t.target("respawn-pane"), ["%1"])
        self.assertEqual(t.panes["%6"]["title"], app.lucy_panes.CONTROL_NAME)   # plan 44 T4d: the old title healed in place

    def test_status_bar_uses_owner_names(self):
        calls = []
        def call(*args):
            calls.append(args)
            return "%1" if args[0] == "show-options" else ""
        with patch.object(app, "main_call", call):
            app.bottom_bar(False)
        bars = " ".join(a[-1] for a in calls if a[:3] == ("set-option", "-t", "main") and a[3].startswith("@bar_"))
        for text in ("F2 Home", "F3 Connections", "F5 Lazy", "F6 Grid", "F7 Logs", "F8 Lucy Control", "F8 Control", "F9 Luke", "F1 Help",
                     "F10 Mind"):
            self.assertIn(" "+text+" ", bars)
        self.assertNotIn("F2 Dashboard", bars)
        self.assertNotIn("F6 Rail", bars)
        flat = " ".join(" ".join(map(str, a)) for a in calls)   # B40: the Quit button asks, then only detaches
        self.assertIn("confirm-before", flat)
        self.assertIn("detach-client", flat)
        self.assertNotIn("kill-session", flat)

    def test_reflow_leaves_fresh_lazy_companions_alone(self):
        """reflow_main moves panes and never makes one (a fresh Lazy makes its own banner and feed)."""
        for companions in (True, False):
            t = LayoutTmux(NEW, NEW_IDS)
            with patch.object(app, "main_call", t):
                app.reflow_main(268, 52, True, companions=companions)
            self.assertFalse(t.ops("split-window"))
            ai, rows = app.home_geometry(268, 52)
            self.assertIn(("move-pane", "-d", "-f", "-h", "-l", str(ai), "-s", "%3", "-t", "%1"), t.calls)
            self.assertIn(("move-pane", "-d", "-v", "-l", str(rows), "-s", "%4", "-t", "%1"), t.calls)

    def test_window_resize_preserves_column(self):
        for width, height in [(268, 52), (138, 35), (80, 24), (230, 60)]:
            t = LayoutTmux([*NEW, ("%5", "LucyTop", "0", "Activity Feed"), ("%6", "LucyTop", "0", "Lazy   ·   F5")],
                           {**NEW_IDS, "@lucy_feed": "%5", "@lucy_header": "%6"}, (width, height-1))
            def reply(*args):
                if args[0] == "display-message" and "#{window_width}|" in args[-1]:
                    return f"{width}|{height-1}|0|%1|%4|%5|%6"
                return t(*args)
            with patch.object(app, "main_call", side_effect=reply):
                app.resize_current()
            batch = next(a for a in t.calls if a[0] == "resize-pane" and "%3" in a)
            sizes = {}
            for index, token in enumerate(batch):
                if token == "resize-pane":
                    pane, axis, value = batch[index+2:index+5]
                    sizes[pane, axis] = int(value)
            ai, rows = app.home_geometry(width, height)
            self.assertEqual(sizes["%3", "-x"], ai)
            self.assertEqual(sizes["%1", "-y"], height-rows-1)
            self.assertFalse(set(batch) & {"move-pane", "select-pane", "respawn-pane", "kill-pane", "-Z"})

    def test_resize_rejoins_stranded_lazy_companions(self):
        # Live bug: a fresh Lazy made its feed and banner while F5 was being moved; they were left in
        # a column of their own beside Home, squeezing the AI column to 4 columns.
        columns = {"%4": "154 61", "%5": "118 35", "%6": "118 35"}
        moves = []
        def reply(*args):
            if args[0] == "display-message" and "#{window_width}|" in args[-1]:
                return "215|57|0|%1|%4|%5|%6"
            if args[0] == "display-message" and "#{pane_left}" in args[-1]:
                return columns[args[3]]
            if args[0] == "move-pane":
                moves.append(args)
            if args[0] == "list-panes":
                return "%1 0 Home     F2\n%3 0 " + LUCY
            if args[0] == "show-options":
                return {"@lucy_C": "%3"}.get(args[-1], "")
            return ""
        with patch.object(app, "main_call", side_effect=reply):
            app.resize_current()
        self.assertEqual([(m[-3], m[-1]) for m in moves], [("%5", "%4"), ("%6", "%4")])
        self.assertIn("-b", moves[1])            # the banner goes above Lazy, the feed below
        self.assertNotIn("-b", moves[0])

    def test_resize_ignores_zoom_and_partial_setup(self):
        with patch.object(app, "main_call", return_value="180|42|0|%1||%5|") as call:
            app.resize_current()
        self.assertEqual(call.call_count, 1)

    def test_resize_while_zoomed_is_deferred_until_unzoom(self):
        with patch.object(app, "main_call", return_value="180|42|1|%1|%4|%5|%6") as call:
            app.resize_current()
        self.assertEqual(call.call_count, 2)
        self.assertEqual(call.call_args.args, ("set-option", "-t", "main", "@lucy_resize_pending", "1"))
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
    STATUS="#{@lucy_status}"   # the status line (plane/statusline.py) at the right end; ⏸ and ⚖ are in it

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
             patch.object(app,"restore_main",return_value="%1"), patch.object(app,"reflow_main"), patch.object(app,"add_lazy",return_value="%4"), \
             patch("subprocess.run",return_value=CompletedProcess([],0,"","")), patch("os.execvp"), \
             patch.object(app.lucy_statusline,"refresh_soon") as marked:
            app.main_page()
        self.bound(calls)
        marked.assert_called_once_with()   # a stored pause or waiting decisions show at once
        right=[a for a in calls if a[:4]==("set-option","-t","main","status-right")]
        self.assertTrue(right and self.STATUS in right[-1][-1])
        fmt=[a for a in calls if a[:4]==("set-option","-t","main","status-format[0]")]
        self.assertTrue(fmt and self.STATUS in fmt[-1][-1].rpartition(app.STATUS_ALIGN)[2] and "@lucy_decisions" not in fmt[-1][-1])   # B26: words or ⚖ n
        calls.clear()
        ids=iter(["%20","%21","%22","%23","%24"])
        def page(*args):
            calls.append(args)
            if args[0]=="list-windows":
                return "@1 LucyTop"
            if args[0] in ("new-window","split-window"):
                return next(ids)
            return ""
        with patch.object(app,"main_call",page), patch.object(app.lucy_statusline,"refresh_soon") as marked:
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
            self.assertIn(("respawn-pane","-t","@2"),self.calls)
            self.assertFalse(any(a[0]=="respawn-window" for a in self.calls))   # B20: respawn-window makes it current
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
    OLD = [("%30", "Control", "0", "Settings     F8"), ("%31", "Control", "0", "Context & Prompts"),
           ("%32", "Control", "0", "Services & Tasks"), ("%34", "Control", "0", "Command & Decisions"),
           ("%33", "Control", "0", "Lucy Claude · Control")]

    def page(self, panes=(), options=None):
        t = LayoutTmux([("%1", "LucyTop", "0", app.HOME_TITLE), ("%3", "LucyTop", "0", LUCY), *panes],
                       {"@lucy_Home": "%1", "@lucy_C": "%3", **(options or {})})
        with patch.object(app, "main_call", t), patch.object(app.lucy_config, "claude_cli", return_value="/x/claude"), \
             patch.object(app.lucy_statusline, "refresh_soon"):
            app.control_page()
        return t

    def test_control_page_creates_window_and_three_panes(self):
        """Fresh: the console (left, top), the leaf pane under it and Luke's column on the right."""
        t = self.page()
        new, = t.ops("new-window")
        self.assertIn("main:", new[new.index("-t")+1])
        self.assertEqual(new[-3:], tuple(app.console_command()))
        self.assertEqual(app.console_command()[-1], "--console")
        console = t.options["@lucy_ctl_console"]
        luke, leaf = t.ops("split-window")
        for flag in ("-f", "-h"):
            self.assertIn(flag, luke)
        self.assertEqual(luke[luke.index("-c")+1], app.REPO)
        self.assertEqual(luke[-2:], ("--launch", "CC"))
        self.assertEqual(luke[luke.index("-l")+1], str(app.control_geometry(200, 50)[0]))
        self.assertIn("-v", leaf)
        self.assertEqual(leaf[leaf.index("-t")+1], console)
        self.assertEqual(leaf[leaf.index("-l")+1], str(app.control_geometry(200, 50)[1]))
        self.assertEqual(t.panes[console]["title"], app.CONSOLE_TITLE)
        self.assertEqual(t.panes[t.options["@lucy_ctl_leaf"]]["title"], app.LEAF_TITLE)
        self.assertEqual(t.panes[t.options["@lucy_ctl_claude"]]["title"], app.lucy_panes.CONTROL_NAME)
        for kind in ("settings", "services", "prompts", "meta"):
            self.assertEqual(t.options["@lucy_ctl_"+kind], console)   # old keys: aliases of the console

    def test_control_layout_has_claude_column(self):
        with patch.object(app.lucy_config, "claude_cli", return_value="/x/claude"):
            self.assertEqual(app.control_command("claude")[-2:], ["--launch", "CC"])
        with patch.object(app.lucy_config, "claude_cli", return_value=None):
            self.assertEqual(app.control_command("claude")[-2:], ["--launch", "CC"])   # the card says Claude is missing (B22)
        for kind in ("settings", "services", "prompts", "meta", "console"):
            self.assertEqual(app.control_command(kind), app.console_command())
        with self.assertRaises(ValueError):
            app.control_command("zsh")

    def test_control_page_idempotent(self):
        t = self.page()
        made = len(t.calls)
        with patch.object(app, "main_call", t), patch.object(app.lucy_statusline, "refresh_soon"):
            app.control_page()
        self.assertFalse([a for a in t.calls[made:] if a[0] in ("new-window", "split-window", "kill-pane", "kill-window",
                                                                 "respawn-pane", "move-pane")])

    def test_heal_recreates_cc_by_title(self):
        """A dead console, leaf or Luke is respawned in place; a missing leaf is split again alone."""
        t = self.page()
        console, leaf, luke = (t.options["@lucy_ctl_"+k] for k in ("console", "leaf", "claude"))
        t.panes[console]["dead"] = t.panes[luke]["dead"] = "1"
        del t.panes[leaf]
        made = len(t.calls)
        with patch.object(app, "main_call", t), patch.object(app.lucy_config, "claude_cli", return_value="/x/claude"), \
             patch.object(app.lucy_statusline, "refresh_soon"):
            app.control_page()
        again = t.calls[made:]
        self.assertEqual(sorted(a[a.index("-t")+1] for a in again if a[0] == "respawn-pane"), sorted([console, luke]))
        self.assertFalse([a for a in again if a[0] == "respawn-pane" and "-k" in a])
        split, = [a for a in again if a[0] == "split-window"]
        self.assertTrue(split[-1].endswith("leaf.md"))   # leaf --watch, or less -R without leaf
        self.assertNotEqual(t.options["@lucy_ctl_leaf"], leaf)

    def test_old_control_upgraded_in_place(self):
        """Today's Lucy Control (five panes) on reattach: the Settings pane becomes the console (respawned in place), the
        old CC pane becomes Luke (a new conversation, as plan 36 T5 decided), the other three close; then the leaf is
        split under the console. Lucy in Home is never touched."""
        t = self.page(self.OLD, {"@lucy_ctl_claude": "%33", "@lucy_ctl_settings": "%30", "@lucy_ctl_meta": "%34"})
        self.assertFalse(t.ops("new-window") or t.ops("kill-window"))
        respawns = {a[a.index("-t")+1]: a for a in t.ops("respawn-pane")}
        self.assertEqual(sorted(respawns), ["%30", "%33"])
        self.assertEqual(respawns["%30"][-1], "--console")
        self.assertEqual(respawns["%33"][-2:], ("--launch", "CC"))
        self.assertEqual(sorted(t.target("kill-pane")), ["%31", "%32", "%34"])
        self.assertEqual(t.options["@lucy_ctl_console"], "%30")
        self.assertEqual(t.options["@lucy_ctl_claude"], "%33")
        self.assertEqual(t.panes["%33"]["title"], app.lucy_panes.CONTROL_NAME)
        self.assertEqual(t.options["@lucy_ctl_meta"], "%30")
        split, = t.ops("split-window")
        self.assertEqual(split[split.index("-t")+1], "%30")
        self.assertIn(("move-pane", "-d", "-f", "-h", "-l", str(app.control_geometry(200, 50)[0]), "-s", "%33", "-t", "%30"), t.calls)
        self.assertNotIn("%3", t.target("respawn-pane") + t.target("kill-pane"))

    def test_lucy_takes_control_column_when_luke_is_in_home(self):
        """F9 on Home put Luke in Home's column: Lucy Control's column then shows Lucy (the voice no window shows)."""
        t = self.page((("%6", "LucyTop", "0", app.lucy_panes.CONTROL_NAME),), {"@lucy_ctl_claude": "%6", "@lucy_C": "%99"})
        luke_split = [a for a in t.ops("split-window") if "-f" in a]
        self.assertEqual(len(luke_split), 1)
        self.assertEqual(luke_split[0][-2:], ("--launch", "C"))
        self.assertEqual(t.panes[t.options["@lucy_C"]]["window"], "Control")
        self.assertEqual(t.options["@lucy_ctl_claude"], "%6")

    def test_concurrent_control_page_makes_one_window(self):
        import threading
        windows=[("@1","LucyTop")]
        call,calls=fake_tmux(windows,.05)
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
        call,calls=fake_tmux(windows)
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
        self.assertEqual(mouse.count("--control --select"),2)   # F8 Lucy Control and the ⚖ of the status line (plane/statusline.py)
        self.assertNotIn("run-shell '",mouse.replace("run-shell -b",""))

    def test_ai_title_click_swaps_and_border_clicks_stay_tmux(self):
        """Plan 36 T11: a click on a pane title (the border line) swaps the voice when that pane is the AI column,
        in the background; on any other pane it only selects it, as tmux does."""
        calls=[]
        with patch.object(app,"main_call",lambda *a:calls.append(a) or ""):
            app.bind_keys("%1","%4")
        bind=next(a for a in calls if a[:3]==("bind-key","-n","MouseDown1Border"))[-1]
        words=shlex.split(bind)
        self.assertEqual(words[:3],["if-shell","-F","#{||:#{==:#{mouse_pane},#{@lucy_C}},#{==:#{mouse_pane},#{@lucy_ctl_claude}}}"])
        self.assertIn("--column-voice swap --window",words[3])
        self.assertTrue(words[3].startswith("run-shell -b"))
        self.assertEqual(words[4],"select-pane -t {mouse}")
        self.assertEqual(app.voice_action("swap"),app.fkey_actions("%1")["F4"].replace("--column-voice lucy","--column-voice swap"))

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

    def test_f8_opens_on_decisions_when_open(self):
        bind=app.control_action()
        branch=shlex.split(bind)[3]   # if-shell -F '#{N/w:Control}' <this> <heal>
        self.assertTrue(branch.startswith("select-window -t main:Control"))
        self.assertIn("if-shell -F '#{@lucy_decisions}'",branch)
        self.assertIn('run-shell -C "select-pane -t #{@lucy_ctl_console}"',branch)
        self.assertIn('send-keys -t #{@lucy_ctl_console} 0',branch)   # Decisions is the console's section 0
        # The heal path (--control --select) does the same once the window exists.
        for marks,expect in (("⚖ 2",True),("",False)):
            calls=[]
            def call(*args):
                calls.append(args)
                if args[0]=="show-options":
                    return {"@lucy_decisions":marks,"@lucy_ctl_console":"%24"}.get(args[-1],"")
                return ""
            with patch.object(app,"main_call",call):
                app.select_control()
            self.assertEqual(calls[0],("select-window","-t","main:Control"))
            self.assertIn(("select-pane","-t","%24"),calls)
            self.assertEqual(("send-keys","-t","%24","0") in calls,expect)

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
