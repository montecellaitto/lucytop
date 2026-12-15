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


HARD = ["Linked claude (pid 48049) with claude (pid 48580): they appeared together on 127.0.0.1:8080 and port 5432.",
        "Disk at ~/Library/Application Support/LucyTop/views/console-abcdefghijklmnop/output.json is 24GB",
        "/Users/someone/Documents/VeryLongProjectFolderName/src/lucytop/core/text.py changed 3 times",
        "sha 3f9a2c7d1e0b4a5c6d7e8f9012345678abcdef01 version 3.12.1-rc1 container lucytop_collector_worker_7",
        "新しいマイクが使用中です ZoomAudioDevice バージョン 3.12.1 ポート 5432 12345678901234567890",
        "x"*70+" 99.5% done"]


@pytest.mark.parametrize("text", HARD)
@pytest.mark.parametrize("width,lead,limit", [(8, "", None), (14, "11:52 ", None), (24, "11:52 Lucy ", None),
                                              (40, "11:52 Lucy ", 2), (80, "", 1), (30, "11:52 ", 2)])
def test_flow_never_breaks_a_word_or_cuts_a_number(text, width, lead, limit):
    """Plan 44 T8: flow/elide keep words whole (a path breaks only after "/", a too-wide word is shortened in its
    middle), never show part of a digit run (only a number wider than the whole line keeps both its ends), stay within
    width, and a capped item keeps a word beside its marker."""
    import re
    from lucytop.core.text import cells, elide, flow
    words, runs = text.split(), set(re.findall(r"\d+", text))
    number = re.compile(r"\d[\d.,:]*")
    lines = flow(text, width, lead=lead, limit=limit, more="… more (Enter)")
    assert 1 <= len(lines) <= (limit or 99)
    if limit and lines[-1].endswith("… more (Enter)"):
        assert lines[-1].strip() != "… more (Enter)", lines
    body = [line[len(lead):] if i == 0 and line.startswith(lead) else line for i, line in enumerate(lines)]
    for line in body:
        assert cells(line) <= width, (width, line)
        for token in line.split():
            if token in ("…", "more", "(Enter)"):
                continue
            head, _, tail = token.partition("…")
            if not (_ and any(number.fullmatch(w) and w.startswith(head) and w.endswith(tail) for w in words)):
                assert set(re.findall(r"\d+", token)) <= runs, token
            ok = (lambda w: head in w and tail in w[w.index(head)+len(head):]) if _ else \
                 (lambda w: any(w[i:].startswith(token) and (i+len(token) == len(w) or token.endswith("/"))
                                for i in [0, *[j+1 for j, ch in enumerate(w) if ch == "/"]]))
            assert any(ok(w) for w in words), (width, token)
    for how in ("middle", "end", None):
        cut = elide(text, width, how)
        assert cells(cut) <= width and set(re.findall(r"\d+", cut)) <= runs, cut


@pytest.mark.parametrize("width", [0, 8, 20, 30, 45, 200])
def test_key_bar_drops_hints_by_priority_never_truncates(width):
    """Plan 44 T8: fit_hints drops the lowest priority first, keeps whole hints in order, and always keeps F1."""
    from lucytop.core.text import cells, fit_hints, key_bar
    hints = [("↑↓ pick", 5), ("F1 help", 0), ("Enter open", 4), ("c right", 2), ("w wrong", 2), ("i ignore", 1),
             ("Tab 焦点", 3)]
    kept = fit_hints(hints, width)
    assert ("F1 help", 0) in kept and kept == [h for h in hints if h in kept]
    dropped = [h for h in hints if h not in kept]
    assert all(d[1] <= k[1] for d in dropped for k in kept if k[0] != "F1 help")
    bar = key_bar(hints, width)
    assert bar.split("  ") == [h[0] for h in kept] and (cells(bar) <= width or kept == [("F1 help", 0)])


import pytest


@pytest.mark.parametrize("text, width, want", [
    ("Connections › Display list = a list of 17 (Enter shows it)", 18, "Connections…"),     # never mid-word
    ("last never  today 0/20 runs", 21, "last never  today…"),                              # a number goes whole
    ("free + inactive 4.0 GB of 48.0 GB", 21, "free + inactive…"),                          # ... with its unit
    ("Lucy · now: disk cleanup · 12 in mind · idle", 34, "Lucy · now: disk cleanup…"),       # a field with a number: whole
    ("Compute & processes", 15, "Compute…"),                                                 # no separator left hanging
    ("held lucy 1, luke 3 · 0 notes today", 21, "held lucy 1, luke…"),                     # a number never ends a cut
    ("› ebook2audiobook-kokoro-ebook2  running", 30, "› ebook2audiobook-kokoro…"),           # a long name: at a part
    ("short", 10, "short"),
])
def test_fit_cuts_at_words_never_numbers(text, width, want):
    from lucytop.core.text import elide, fit
    assert fit(text, width) == want and elide(text, width, "end") == want and len(want) <= width
