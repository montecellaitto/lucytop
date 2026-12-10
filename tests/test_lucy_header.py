import re
import unittest
from unittest.mock import patch
import lazy_header


class HeaderTests(unittest.TestCase):
    def test_render(self):
        for width,height in [(28,4),(46,6),(46,11),(52,18),(82,18)]:
            rows=lazy_header.layout(width,height)
            self.assertLessEqual(len(rows),height)
            self.assertIn("\033[1;33m",rows[0])
            self.assertIn("\033[1;36m","".join(rows))
            self.assertTrue(all(len(re.sub(r"\033\[[0-9;]*m","",r))<=width for r in rows))
        self.assertIn("Capture paused","".join(lazy_header.layout(82,18,"off")))

    def test_pinned_above_target(self):
        with patch.object(lazy_header.sp,"check_output",side_effect=["82 40","%5"]) as command,patch.object(lazy_header.sp,"run"):
            self.assertEqual(lazy_header.pin("%4","/tmp/test"),"%5")
            split=command.call_args_list[1].args[0]
            self.assertIn("-b",split)
            self.assertEqual(split[split.index("-t")+1],"%4")
            self.assertEqual(split[split.index("-l")+1],"18")
