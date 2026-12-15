"""Pure terminal layout routines. Input records retain their original values. One unit style for sizes (B34):
size_text, size_bytes and same_units, by ui.units."""
import os
import re
import textwrap


def fit(text, width):
    """Clip text to width, marking a cut with "…". Control characters become spaces. The cut falls at a word
    boundary (cut_words): a word, a number or a number's unit is dropped whole, never shown in part."""
    text="".join(ch if ch.isprintable() else " " for ch in str(text))
    if width<=0:
        return ""
    return text if len(text)<=width else cut_words(text,width-1)+"…"


_TRAIL=" ·›=,:;|-–—(/&+"   # what a cut never ends on: a separator left hanging before the "…"
_UNIT=re.compile(r"[A-Za-z%°]{1,3}[,;.)]?")   # a short unit after a number (4.0 GB, 3 s, 12 %): kept with it or dropped with it


def cut_words(text, size):
    """The longest start of text within size characters that ends at a word boundary, with no separator left
    hanging: a word is never split, a number never cut and never parted from its unit (the number goes too). One
    word longer than size (a path, an id) is the last resort: cut there, but never inside a digit run."""
    text=str(text)
    if len(text)<=size:
        return text
    if size<=0:
        return ""
    if text[size]==" ":
        head=text[:size]
    else:
        cut=text.rfind(" ",0,size)
        part=max((i for i in range(max(cut,0)+1,size+1) if text[i] in "-_./:" and not text[i-1].isdigit()),
                 default=-1)   # a long word (a name, a key, a path) cut in it: at its last part, never inside a number
        word=text[cut+1:].split(" ",1)[0]
        if part>0 and (cut<=0 or len(word)>size-cut-1 and size-part<=size//2):
            head=text[:part+(text[part]=="/" and part<size)]
        else:
            head=text[:cut] if cut>0 else text[:_whole_digits(text,size)]
    words=head.rstrip().split(" ")
    rest=text[len(head):].split()
    if len(words)>1 and _NUMBER.fullmatch(words[-1].strip("()[],;")) and rest and _UNIT.fullmatch(rest[0]):
        head=head.rstrip()[:-len(words[-1])]   # "4.0" without its "GB": both go
    number=lambda w: re.match(r"[#~(+-]?\d",w)
    for _ in range(4):   # bounded: each pass only shortens
        head=head.rstrip(_TRAIL)
        field=max(head.rfind(" · "),head.rfind("  "))   # the last field ("a · b") or column ("a  b") kept in part
        kept=head[field:].split() if field>0 else []
        if kept and len(kept)<=3 and any(number(k) for k in kept):   # a short field cut after its number goes whole
            head=head[:field]   # ("· 1 in…", "today 0/20…" never show: "1 in mind", "today 0/20 runs" are one field)
        elif len(head.split(" "))>1 and number(head.split(" ")[-1]):   # a number never ends a cut: what follows it
            head=head[:head.rfind(" ")]   # (its unit, its count) may be what it means
        else:
            break
    return head.rstrip(_TRAIL)


def cap(text, most):
    """Cut text to most characters, marking a cut with "…" (None: no cap)."""
    return text if most is None or len(text)<=most else text[:most-1]+"…"


def one_line(text):
    """One line: non-printable characters become spaces, runs of white space one space."""
    return " ".join("".join(ch if ch.isprintable() else " " for ch in str(text)).split())


def wrap(value, width, full=False):
    """Wrap at word boundaries. A single word wider than the line is cut with "…",
    unless full=True (drill-down views), where it is split so nothing is lost."""
    width=max(1,width)
    result=[]
    for line in value.split("\n"):
        # Paths stay readable in full; they have no better break points.
        split=full or any(len(t)>width and "/" in t for t in line.split())
        pieces=textwrap.wrap(line,width=width,break_on_hyphens=False,
                             break_long_words=split,replace_whitespace=False) or [""]
        result.extend(p if split else fit(p,width) for p in pieces)
    return result


def columns(records,width):
    """Align related records. Stack complete fields when the columns won't fit."""
    cells=[s.split(" · ") for s in records]
    sizes=[max(len(row[i]) for row in cells if i<len(row))
           for i in range(max(map(len,cells),default=0))]
    for row in cells:
        if sum(sizes)+3*(len(sizes)-1)<=width:
            yield ["   ".join(v.ljust(sizes[i]) for i,v in enumerate(row)).rstrip()]
        else:
            yield [piece for field in row for piece in wrap(field,width)]


def pair_lines(label,value,width,stop):
    """Wrap a label and value without breaking indentation on continuation lines."""
    stop=min(stop,max(1,width//2))
    if width<20 or len(label)+2>stop:
        indent=" "*min(3,max(0,width-1))
        return wrap(label,width,True)+[indent+p for p in wrap(value,width-len(indent),True)]
    return [(label if i==0 else "").ljust(stop)+p for i,p in enumerate(wrap(value,width-stop,True))]


def chip_spans(items, width, start=1):
    """Lay out key chips "KEY label" left to right: [(x, key_text, label, action)]
    for those that fit. items are (key_text, label, action); action is what a click sends."""
    out,x=[],start
    for key,label,action in items:
        need=len(key)+2+(len(label)+2 if label else 0)
        if x+need>width:
            break
        out.append((x,key,label,action))
        x+=need+1
    return out


def draw_chips(put, y, items, width, key_style, label_style, start=1):
    """Draw chips with put(y, x, text, style) as a coloured key box and a gray label.
    Returns [(x0, x1, action)] click spans."""
    spans=[]
    for x,key,label,action in chip_spans(items,width,start):
        style=key_style(action) if callable(key_style) else key_style
        put(y,x,f" {key} ",style)
        end=x+len(key)+2
        if label:
            put(y,end,f" {label} ",label_style)
            end+=len(label)+2
        spans.append((x,end,action))
    return spans


# Sizes (B34): one style everywhere, ui.units (names: binary steps of 1024; decimals). A size read from a tool keeps
# its own meaning: a lone K/M/G/T (sysctl) and KiB/MiB/GiB are binary, kB/KB/MB/GB/TB (docker) decimal.
_SIZE = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s?(B|[kKMGTP]i?B|[KMGTP])(?![\w/])")
_SCALE = {"B": 1, "K": 2**10, "M": 2**20, "G": 2**30, "T": 2**40, "P": 2**50}


def _units():
    try:
        import lucytop.core.config as lucy_config
        got = lucy_config.get("ui.units")
        return list(got["names"]), int(got["decimals"])
    except Exception:
        return ["B", "KiB", "MiB", "GiB", "TiB", "PiB"], 1


def size_text(n):
    """A byte count in the one unit style (ui.units: 14.5 GiB, 512 MiB, 900 B)."""
    names, decimals = _units()
    n, step = float(n), 0
    while abs(n) >= 1024 and step < len(names)-1:
        n, step = n/1024, step+1
    return f"{n:.0f} {names[0]}" if step == 0 else f"{n:.{decimals}f} {names[step]}"


def size_bytes(text):
    """Bytes from a size as tools print it (10696.00M, 12.3GB, 4 KiB), or None."""
    m = _SIZE.fullmatch(str(text).strip())
    if not m:
        return None
    number, unit = float(m[1]), m[2]
    if unit == "B":
        return number
    letter = unit[0].upper()
    decimal = unit.endswith("B") and "i" not in unit
    return number*(1000**"BKMGTP".index(letter) if decimal else _SCALE[letter])


def same_units(text):
    """Every size in text rewritten in the one unit style (size_text); the rest of the text unchanged."""
    return _SIZE.sub(lambda m: size_text(size_bytes(m[0])), str(text))


# Readable text (plan 44 T8): width-aware wrapping that never breaks a word or cuts a number, elision, repeat folding
# and a key-bar fitter. Every routine walks its input once (no backtracking regex); widths are terminal cells.
_NUMBER = re.compile(r"[+-]?\d[\d.,:_]*[A-Za-z%]{0,3}")   # 48049, 24GB, 12.5%, 11:52: never cut, never elided


def cells(text):
    """Terminal cells text takes: wide (East Asian W/F) characters count 2, combining marks 0."""
    text = str(text)
    if text.isascii():
        return len(text)
    import unicodedata
    return sum(0 if unicodedata.combining(ch) else 2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in text)


def _width(ch):
    return 1 if ch < "\u0300" else cells(ch)   # below the combining marks: one cell


def _clean(text):
    return "".join(ch if ch.isprintable() else " " for ch in str(text))


def _head(text, width):
    """The longest prefix of text within width cells."""
    used = 0
    for i, ch in enumerate(text):
        used += _width(ch)
        if used > width:
            return text[:i]
    return text


def _tail(text, width):
    """The longest suffix of text within width cells."""
    used = 0
    for i in range(len(text)-1, -1, -1):
        used += _width(text[i])
        if used > width:
            return text[i+1:]
    return text


def _whole_digits(text, size):
    """size (a kept prefix's length in characters), moved back so the prefix never ends inside a digit run."""
    if 0 < size < len(text) and text[size-1].isdigit() and text[size].isdigit():
        while size and text[size-1].isdigit():
            size -= 1
    return size


def _text(name, fallback):
    try:
        import lucytop.core.config as lucy_config
        return str(lucy_config.get(f"ui.text.{name}") or fallback)
    except Exception:
        return fallback


def elide(text, width, how=None):
    """Text within width cells, shortened with "…": how="middle" keeps both ends (paths: ~/Documents/…/output; ids),
    "end" keeps the start (prose); None picks middle for one token, end for text with spaces. A digit run is never
    shown in part: it is kept whole or left out, except a number token wider than width, the last resort, which keeps
    both its ends (127.0…:8080)."""
    text = _clean(text)
    if width <= 0:
        return ""
    if cells(text) <= width:
        return text
    if width == 1:
        return "…"
    if _NUMBER.fullmatch(text):   # the last resort for a number wider than the line: both ends kept, 127.0…:8080
        right = (width-1)//2
        return _head(text, width-1-right)+"…"+_tail(text, right)
    how = how or ("end" if " " in text.strip() else "middle")
    if how == "end":
        head = _head(text, width-1)
        return cut_words(text, len(head))+"…"
    if "/" in text.strip("/"):
        got = _path_middle(text, width)
        if got:
            return got
    right = (width-1)//2
    head, tail = _head(text, width-1-right), _tail(text, right)
    lead = _whole_digits(text, len(head))
    start = len(text)-len(tail)
    while 0 < start < len(text) and text[start-1].isdigit() and text[start].isdigit():
        start += 1
    return text[:lead]+"…"+text[start:]


def _path_middle(text, width):
    """~/Documents/…/output: the most leading folders that fit with the last part, or None."""
    stem, _, last = text.rstrip("/").rpartition("/")
    last += text[len(text.rstrip("/")):]
    tail = "/…/"+last
    room = width-cells(tail)
    if room <= 0:
        return None
    parts, keep, used = stem.split("/"), [], 0
    for part in parts:
        add = cells(part)+(1 if keep else 0)
        if used+add > room:
            break
        keep.append(part)
        used += add
    if not keep:
        return None
    return "/".join(keep)+tail


def _pieces(word):
    """A path's pieces, each ending in "/" but the last: where it may break."""
    out, start = [], 0
    for i, ch in enumerate(word):
        if ch == "/":
            out.append(word[start:i+1])
            start = i+1
    if start < len(word):
        out.append(word[start:])
    return out


def flow(text, width, lead="", hang=None, limit=None, more=None):
    """Wrap text at word boundaries into lines of at most width cells. The first line starts with lead; continuation
    lines are indented hang cells (default: lead's width), a hanging indent. A word is never split: pids, ports,
    versions, hashes, ids and names stay whole; a path breaks only after "/"; a word wider than the line is shortened
    in its middle (elide); a number (an address, a long count) is never cut: when it is wider than the indented
    line it starts at the left edge, and only one wider than the whole line is shortened in its middle (127.0…:8080).
    No line is ever wider than width. Newlines are kept.
    limit: at most this many lines; the last kept one then ends with more (ui.text.more, "… more (Enter)")."""
    width = max(1, int(width))
    lead = _clean(lead)
    hang = cells(lead) if hang is None else max(0, int(hang))
    hang = min(hang, width//2)
    lines, indent = [], " "*hang
    first = lead if cells(lead)+4 <= width else ""
    if lead and not first:
        lines.append(elide(lead, width, "end"))
    line = [first or indent]
    used, start = cells(line[0]), True   # start: the line holds only its lead or indent so far
    floor = len(line[0])

    def emit():
        nonlocal line, used, start
        lines.append("".join(line).rstrip())
        line, used, start = [indent], hang, True

    def put(piece, gap):
        nonlocal used, start
        space = gap and not start
        line.append(" "*space+piece)
        used += cells(piece)+space
        start = False

    full = limit+1 if limit else None
    for n, para in enumerate(_clean_lines(text)):
        if full and len(lines) >= full:
            break
        if n:
            emit()
        for word in para.split():
            if full and len(lines) >= full:
                break
            w = cells(word)
            if used+(not start)+w <= width:
                put(word, True)
                continue
            if w <= width-hang and (not start or used > hang):
                emit()
                put(word, True)
                continue
            if "/" in word.strip("/"):
                for i, piece in enumerate(_pieces(word)):
                    if used+(i == 0 and not start)+cells(piece) > width and not start:
                        emit()
                    if cells(piece)+(i == 0 and not start) > width-used:
                        piece = elide(piece, width-used-(i == 0 and not start), "middle")
                    put(piece, i == 0)
                continue
            if not start or (used > hang and _NUMBER.fullmatch(word)):
                emit()
            if _NUMBER.fullmatch(word):
                if w > width-hang:   # too wide for the indent: it starts at the left edge
                    line, used = [""], 0
                put(word if w <= width else elide(word, width), True)
            else:
                put(elide(word, width-used, "middle"), True)
    if not start or not lines:
        lines.append("".join(line).rstrip())
    if limit and len(lines) > limit:
        lines = lines[:limit]
        more = _clean(more if more is not None else _text("more", "… more (Enter)"))
        last, keep = lines[-1], (floor if limit == 1 and first else hang)
        while cells(last)+1+cells(more) > width:
            cut = last.rfind(" ", keep)
            if cut <= keep:   # one word left: shortened to keep it beside the marker when there is room
                room = width-cells(last[:keep])-1-cells(more)
                word = elide(last[keep:].strip(), room) if room >= 2 else ""
                last = last[:keep]+(word if word.strip("…") else "")
                break
            last = last[:cut]
        tail = last.rstrip()+" "+more if last[keep:].strip() else last[:keep]+more
        lines[-1] = tail if cells(tail) <= width else more if cells(more) <= width else "…"
    return lines


def _clean_lines(text):
    return [_clean(p) for p in str(text).split("\n")]


def fold_repeats(items, key=None, when=None):
    """Fold repeats: [(item, n, since)] in time order, one row per key (default: the item itself) at its newest
    occurrence, n times seen, since the first one's when(item) (or None). items run oldest first."""
    key = key or (lambda item: item)
    items = list(items)
    seen = {}
    for item in items:
        k = key(item)
        if k in seen:
            seen[k][0] += 1
        else:
            seen[k] = [1, when(item) if when else None]
    out, done = [], set()
    for item in reversed(items):
        k = key(item)
        if k not in done:
            done.add(k)
            out.append((item, *seen[k]))
    out.reverse()
    return out


def repeat_note(n, since=None):
    """ "× 6 since 11:22" (ui.text.repeat; ui.text.repeat_bare without a time), or "" for a single occurrence."""
    if n < 2:
        return ""
    import string
    if since is None:
        return string.Template(_text("repeat_bare", "× $n")).safe_substitute(n=n)
    return string.Template(_text("repeat", "× $n since $since")).safe_substitute(n=n, since=since)


def fit_hints(hints, width, sep="  ", cost=None):
    """Key-bar hints that fit width, in their order. hints: [(text, priority, ...)], a higher priority stays longer
    (ties: the rightmost goes first). A hint is never truncated, only dropped; one whose text starts with "F1" is
    always kept. cost(hint) gives a hint's cells (default: its text's)."""
    hints = list(hints)
    cost = cost or (lambda hint: cells(hint[0]))
    sizes = [cost(h) for h in hints]
    keep, gap, count = [True]*len(hints), cells(sep), len(hints)
    total = sum(sizes)+gap*max(0, count-1)
    for i in sorted(range(count), key=lambda i: (hints[i][1], -i)):
        if total <= width:
            break
        if str(hints[i][0]).split(" ", 1)[0] == "F1":
            continue
        keep[i], count = False, count-1
        total -= sizes[i]+(gap if count else 0)
    return [h for h, k in zip(hints, keep) if k]


def key_bar(hints, width, sep="  "):
    """The key bar's text: fit_hints' hints joined by sep."""
    return sep.join(str(h[0]) for h in fit_hints(hints, width, sep))


# Palette (plan 44 T8): ui.palette roles as curses attributes. Truecolor where curses has direct colour, else the
# 256-colour index, else the 8-colour name, else attributes only (NO_COLOR, no colour). Colour is never the only
# signal: callers keep their glyphs (✓, ?, the voice name).
PALETTE_PAIRS = 200   # first colour pair the palette takes (the views' own pairs stay under 100)
_EIGHT = ("black", "red", "green", "yellow", "blue", "magenta", "cyan", "white")
_TONES = {}


def palette_roles():
    """{role: (hex, index256, name8, {"bold","dim","italic"})} from ui.palette."""
    try:
        import lucytop.core.config as lucy_config
        got = lucy_config.get("ui.palette") or {}
    except Exception:
        got = {}
    out = {}
    for role, spec in got.items():
        parts = str(spec).split()
        if len(parts) >= 3 and parts[0].startswith("#") and parts[1].isdigit() and parts[2] in _EIGHT:
            out[role] = (parts[0], int(parts[1]), parts[2], set(parts[3:]))
    return out


def palette_depth(colors, extended=False, env=None):
    """24 (truecolor), 256, 8 or 0 colours to draw with: 0 under NO_COLOR."""
    env = os.environ if env is None else env
    if "NO_COLOR" in env or not colors or colors < 8:
        return 0
    if extended and colors >= 2**24:
        return 24
    return 256 if colors >= 256 else 8


def tones(fresh=False):
    """{role: curses attribute} for ui.palette, set up once per process once curses has started."""
    if _TONES and not fresh:
        return _TONES
    import curses
    roles = palette_roles()
    try:
        has = curses.has_colors()
        colors, pairs = curses.COLORS, curses.COLOR_PAIRS
        extended = bool(getattr(curses, "has_extended_color_support", lambda: False)())
    except Exception:   # curses has not started: attributes only, and not remembered
        has, colors, pairs, extended, fresh = False, 0, 0, False, None
    depth = palette_depth(colors if has else 0, extended)
    if depth and pairs < PALETTE_PAIRS+len(roles)+1:
        depth = 0
    background = -1
    if depth:
        try:
            curses.use_default_colors()
        except curses.error:
            background = curses.COLOR_BLACK
    out = {}
    for n, (role, (hexa, index, name, words)) in enumerate(roles.items(), PALETTE_PAIRS):
        attr = (curses.A_BOLD if "bold" in words else 0) | (getattr(curses, "A_ITALIC", 0) if "italic" in words else 0)
        if not depth:
            out[role] = attr | (curses.A_DIM if "dim" in words else 0)
            continue
        colour = int(hexa[1:], 16) if depth == 24 else index if depth == 256 else _EIGHT.index(name)
        try:
            if role == "ground":
                curses.init_pair(n, -1 if background == -1 else curses.COLOR_WHITE, colour)
            else:
                curses.init_pair(n, colour, background)
            out[role] = curses.color_pair(n) | attr | (curses.A_DIM if depth == 8 and "dim" in words else 0)
        except (curses.error, ValueError, OverflowError):
            out[role] = attr | (curses.A_DIM if "dim" in words else 0)
    if fresh is None:
        return out
    _TONES.clear()
    _TONES.update(out)
    return _TONES


def tone(role):
    """One ui.palette role's curses attribute (0 for an unknown role)."""
    return tones().get(role, 0)
