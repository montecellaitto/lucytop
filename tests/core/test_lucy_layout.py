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
