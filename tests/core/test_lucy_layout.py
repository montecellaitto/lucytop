import unittest
from lucytop.core.text import columns, pair_lines, wrap

class LayoutTests(unittest.TestCase):
    def test_column_stops(self):
        rows=list(columns(["a · 42","long · 12"],24))
        self.assertEqual(rows[0][0].index("42"),rows[1][0].index("12"))
        self.assertEqual(list(columns(["abc · 123"],7)),[["abc","123"]])
    def test_long_paths(self):
        path="/Applications/VeryLongApplication.app/Contents/MacOS/Example"
        for width in (14,32,90):
            lines=pair_lines("Location",path,width,20)
            self.assertTrue(all(len(line)<=width for line in lines))
            self.assertEqual("".join(s.strip() for s in lines).replace("Location","").strip(),path)
    def test_explicit_newlines(self):
        self.assertEqual(wrap("first\n\nsecond",36),["first","","second"])


import pytest


@pytest.mark.parametrize("raw,want", [("10696.00M", "10.4 GiB"), ("3GB", "2.8 GiB"), ("512 KiB", "512.0 KiB"),
                                      ("total = 12288.00M  used = 900K", "total = 12.0 GiB  used = 900.0 KiB"),
                                      ("12 apps · 4 MB/s", "12 apps · 4 MB/s")])
def test_sizes_take_one_unit_style(raw, want):
    """B34: same_units rewrites every size a tool printed (binary K/M/G and KiB, decimal kB/MB/GB) in ui.units' style."""
    from lucytop.core.text import same_units
    assert same_units(raw) == want
