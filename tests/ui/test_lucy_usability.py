import re
import unittest
from types import SimpleNamespace
from unittest.mock import patch
import lucytop.cli as app
import lucytop.ui.overview as ui
from lucytop.core.text import fit, wrap


def button(key, label, short):
    return (key, label, short, "")


class StatusBarTests(unittest.TestCase):
    def test_threshold_is_rendered_width_and_numeric(self):
        buttons = [button("quit","Q Quit","Quit"), button("Home","F2 Dashboard","F2 Dash"),
                   button("L","L Logs","L Logs"), button("detach","Detach","Detach")]
        tiers = app.status_tiers(buttons)
        visible = re.sub(r"#\[[^]]*\]", "", tiers["long"][1])
        self.assertEqual(tiers["long"][0], len(visible)+app.lucy_statusline.PAUSE_CELLS)   # ⏸ PAUSED reserved (B33)
        self.assertLess(tiers["tiny"][0], tiers["short"][0])
        self.assertNotIn("Detach", tiers["tiny"][1])
        form = app.status_format(tiers)
        self.assertIn("#{e|>=:#{client_width},#{e|+:%d,#{@lucy_status_w}}}" % tiers["long"][0], form)
        self.assertNotIn("#{>=:", form)


class RailKeyTests(unittest.TestCase):
    def run_key(self, busy):
        calls = []
        def call(*args):
            calls.append(args)
            if args[:2] == ("show-options","-pqv"):
                return busy
            if args[0] == "show-options":
                return "%0"
            return ""
        with patch.object(app, "main_call", side_effect=call), patch.object(app, "main_focus", return_value=""):
            app.open_view(None, SimpleNamespace(main_pane=True), "4")
        return [a for a in calls if a[0] == "send-keys"]

    def test_key_reaches_grid_only(self):
        self.assertEqual(len(self.run_key("")), 1)
        self.assertEqual(self.run_key("1"), [])


class HeaderFitTests(unittest.TestCase):
    def test_zoom_keeps_esc_back(self):
        for w in range(12, 120):
            head, hint = ui.fit_header(" LucyTop   Summary   LIVE   12:00:00",
                                       "Esc back   ↑↓ scroll   [ ] groups", w, "   12:00:00")
            self.assertTrue(hint.startswith("Esc back"), w)
            self.assertLess(len(head)+len(hint)+2, w)
        head, _ = ui.fit_header(" LucyTop   LIVE   12:00:00", "Esc back   ↑↓ scroll", 40, "   12:00:00")
        self.assertEqual(head, " LucyTop   LIVE")

    def test_help_fits(self):
        for h in range(4, 30):
            lines = ui.help_lines(h, 50)
            self.assertLessEqual(len(lines), h-1)
            self.assertTrue(all(len(line) <= 48 for line in lines))


class WrapTests(unittest.TestCase):
    def test_words_are_not_split(self):
        self.assertEqual(wrap("state inactive", 6), ["state", "inact…"])
        self.assertEqual(wrap("com.apple.Virtualization", 10), ["com.apple…"])
        self.assertEqual(wrap("com.apple.Virtualization", 10, True), ["com.apple.", "Virtualiza", "tion"])

    def test_fit(self):
        self.assertEqual(fit("abc\tdef", 10), "abc def")
        self.assertEqual(fit("abcdef", 4), "abc…")
        self.assertEqual(fit("abc", 0), "")


class HeaderNameTests(unittest.TestCase):
    def test_dashboard_pane_header_uses_owner_name(self):
        self.assertEqual(ui.header_name(True), "Dashboard")
        self.assertEqual(ui.header_name(False), "LucyTop")   # single-pane mode outside tmux is the whole app
        import inspect
        self.assertNotIn('f" LucyTop   {', inspect.getsource(ui.overview))
