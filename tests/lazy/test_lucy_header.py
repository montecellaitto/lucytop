import re
import unittest
from unittest.mock import patch
import lucytop.lazy.header as lazy_header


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
            self.assertEqual(split[split.index("-l")+1],"11")


class NarrowHeaderTests(unittest.TestCase):
    def test_rows_fit_without_cutting_words(self):
        strip=lambda r:re.sub(r"\033\[[0-9;]*m","",r)
        vocabulary={"I/O"}
        for mode in ("on","off","local"):
            for height in range(4,19):
                for width in (20,82):
                    vocabulary.update(w for r in lazy_header.layout(width,height,mode) for w in strip(r).split())
        for mode in ("on","off","local"):
            for width in range(20,60):
                for height in range(4,19):
                    for row in lazy_header.layout(width,height,mode):
                        text=strip(row)
                        self.assertLessEqual(len(text),width,(width,height,text))
                        for word in text.split():
                            self.assertIn(word,vocabulary,(width,height,text))
