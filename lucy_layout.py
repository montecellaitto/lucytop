"""Pure terminal layout routines. Input records retain their original values."""
import textwrap


def wrap(value, width):
    width=max(1,width)
    return [piece for line in value.split("\n")
            for piece in (textwrap.wrap(line,width=width,break_on_hyphens=False,
                                        replace_whitespace=False) or [""])]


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
        return wrap(label,width)+[indent+p for p in wrap(value,width-len(indent))]
    return [(label if i==0 else "").ljust(stop)+p for i,p in enumerate(wrap(value,width-stop))]
