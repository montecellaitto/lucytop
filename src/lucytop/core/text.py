"""Pure terminal layout routines. Input records retain their original values."""
import textwrap


def fit(text, width):
    """Clip text to width, marking a cut with "…". Control characters become spaces."""
    text="".join(ch if ch.isprintable() else " " for ch in str(text))
    if width<=0:
        return ""
    return text if len(text)<=width else text[:width-1]+"…"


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
