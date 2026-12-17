"""The attention graph (plan 44 T7): a view of a voice's attention, drawn by our own renderer into the Mind window's
left pane (m toggles it with the card). The focus ◎ (mind.now) sits in the middle, the things in mind around it in
rings by link distance; edges are box lines, solid for facts and links, dashed for similarity and hypotheses
(mindwindow.dashed); glyphs come from mind.attention.glyphs and ▲▼ show as brightness. At most mind.graph_nodes nodes;
past mind.graph_max_draw, or when it can't be placed without overlap, the same things as a list. Every node and edge
is a click region: a click selects a node (a second click or Enter opens its card) and the steering keys act on it
through the window's steer path; a click on an edge says the relation in words. Mermaid stays an export (--mind graph,
and ⧉ opens the Mermaid pane). The data is read on the feed's pool (build); drawing is pure and bounded by the cap."""
import math
import sqlite3
import time

import lucytop.core.config as lucy_config
import lucytop.plane.store as lucy_store
import lucytop.ui.mindwindow as mw
import lucytop.knowledge.stacks as lucy_stacks


def setting(key):
    return (lucy_config.get("ui.mind_window.graph") or {}).get(key)


def _cap():
    return max(1, int(lucy_config.get("mind.graph_nodes")))


# ---- the data (the feed's pool) -----------------------------------------------------------------------------------

def build(voice, now=None):
    """{center: {id, label}, nodes: [{id, label, kind, glyph, trend, section}], edges: [{src, dst, rel, dashed}]} of the
    voice's attention: the focus (mind.now) and what attention() lists (In mind, Ideas, Concepts), at most
    mind.graph_nodes things with the centre, and the open statements between them. Read-only, masked."""
    import lucytop.knowledge.attention as lucy_attention
    import lucytop.knowledge.mind as lucy_mind
    now = time.time() if now is None else now
    got = lucy_attention.attention(voice, now=now).as_dict()
    db = lucy_mind.read_only()
    try:
        current = lucy_mind.Mind.now_of(lucy_mind.Reader(db), voice) if db is not None else None
    except sqlite3.Error:
        current = None
    center = {"id": (current or {}).get("ref") or None, "label": _plain(mw._masked(lucy_attention.now_words(current) if current else ""))}
    nodes, seen = [], {center["id"]} - {None}
    for section in ("in_mind", "ideas", "concepts"):
        for i in got.get(section) or ():
            if i.get("id") and i["id"] not in seen and len(nodes) < _cap()-1:
                seen.add(i["id"])
                nodes.append({"id": i["id"], "label": _plain(mw._masked(i.get("label") or i.get("text"))), "section": section,
                              "kind": i.get("kind") or {"ideas": "hypothesis", "concepts": "concept"}.get(section, "thing"),
                              "glyph": i.get("glyph") or "·", "trend": i.get("trend") or "", "text": _plain(mw._masked(i.get("text")))})
    edges = []
    if db is not None:
        try:
            ids = [x for x in ({center["id"]} | seen) if x]
            marks = ",".join("?"*len(ids))
            for i in ids:
                for src, dst, kind, rel, status, source in db.execute(
                        f"SELECT src, dst, kind, rel, status, source FROM edges WHERE src=? AND dst IN ({marks}) AND valid_to IS NULL",
                        (i, *ids)).fetchall():
                    if src != dst and (lucy_stacks.STACK_REF not in str(source or "") or lucy_stacks.cloud_ok({"source": source})):   # plan 42 x 44
                        e = {"src": src, "dst": dst, "kind": kind, "rel": rel, "status": status}
                        edges.append({"src": src, "dst": dst, "rel": mw.relation(e, 40), "dashed": bool(mw.dashed(e))})
            edges += _shared(db, ids, {frozenset((e["src"], e["dst"])) for e in edges})
        except sqlite3.Error:
            pass
        finally:
            db.close()
    return lucy_store.mask({"center": center, "nodes": nodes, "edges": edges})


def _shared(db, ids, joined):
    """Two ideas about the same thing, with no link of their own: a dashed edge that names the thing."""
    marks, out = ",".join("?"*len(ids)), []
    for a, b, what in db.execute(f"SELECT a.src, b.src, COALESCE(n.label, a.dst) FROM edges a JOIN edges b ON b.dst=a.dst AND b.src>a.src LEFT JOIN "
                                 f"main.nodes n ON n.id=a.dst WHERE a.src IN ({marks}) AND b.src IN ({marks}) AND a.kind='about' AND b.kind='about' "
                                 "AND a.valid_to IS NULL AND b.valid_to IS NULL AND a.dst NOT LIKE 'memory:%' AND a.dst NOT LIKE 'person:%'", (*ids, *ids)):
        if frozenset((a, b)) not in joined:
            joined.add(frozenset((a, b)))
            out.append({"src": a, "dst": b, "rel": f"both about {_plain(mw._masked(what))[:40]}", "dashed": True})
    return out


# ---- the drawing (pure, bounded by the cap) -------------------------------------------------------------------------

def rings(data):
    """{node id: ring} by link distance from the centre (undirected, breadth first); things the centre doesn't reach
    sit one ring further out than the farthest reached (all on ring 1 when none is reached)."""
    near = {}
    for e in data["edges"]:
        near.setdefault(e["src"], set()).add(e["dst"])
        near.setdefault(e["dst"], set()).add(e["src"])
    start = data["center"]["id"]
    dist, frontier = ({start: 0}, [start]) if start else ({}, [])
    while frontier:
        nxt = []
        for n in frontier:
            for m in near.get(n, ()):
                if m not in dist:
                    dist[m] = dist[n]+1
                    nxt.append(m)
        frontier = nxt
    far = max([d for d in dist.values()] or [0])+1
    return {x["id"]: dist.get(x["id"], far) for x in data["nodes"]}


class Drawing:
    """rows: [(text, [(piece, style)])] exactly h rows; regions: [(row, col0, col1, action)] with action
    "node:<i>" or "edge:<j>"; drawn: False when it fell back to the list."""
    def __init__(self, rows, regions, drawn):
        self.rows, self.regions, self.drawn = rows, regions, drawn


def _plain(text):
    """One line with no control characters (NUL, ESC, C0): curses refuses a NUL and an ESC shifts the click regions."""
    from lucytop.core.text import _clean
    return " ".join(_clean(text or "").split())


def _box(node, center=False, most=0):
    """A node's mark and label, the label cut at a word (core/text elide: never a word or a number in part) to most
    cells: at least mind.graph_label_chars, more where the drawing has room (_place: a ring's share of the width; the
    list: the line); None: whole (its card)."""
    from lucytop.core.text import elide
    text = _plain(node["label"] or node.get("id") or "")
    if most is not None:
        text = elide(text, max(4, int(lucy_config.get("mind.graph_label_chars")), int(most)), "end")
    return _plain(f"{setting('center') if center else node['glyph']} {text}")


def _style(node, voice, selected):
    if selected:
        return "select"
    marks = lucy_config.get("mind.attention.trends") or {}
    return "head" if node.get("trend") and node["trend"] == marks.get("up") else \
        "dim" if node.get("trend") and node["trend"] == marks.get("down") else "norm"


def too_big(data):
    big = lucy_config.get("mind.graph_max_draw") or {}
    return len(data["nodes"])+1 > int(big.get("nodes", 16)) or len(data["edges"]) > int(big.get("edges", 24))


def draw(data, voice, w, h, sel=None):
    """The graph for a w x h body, else the list (past graph_max_draw, too small, or no placement without overlap)."""
    from lucytop.core.text import cells
    nodes = data["nodes"][:_cap()-1]
    if not too_big(data) and w >= 20 and h >= 5:
        got = _place(data, nodes, voice, w, h, sel)
        if got is not None:
            return got
    return as_list(data, nodes, voice, w, h, sel)


def _place(data, nodes, voice, w, h, sel):
    from lucytop.core.text import cells
    grid = [[" "]*w for _ in range(h)]
    style = [["norm"]*w for _ in range(h)]
    owner = [[None]*w for _ in range(h)]   # "n<i>" a label cell, "e<j>" an edge cell
    boxes = {}   # node index (-1 the centre) -> (row, x0, x1)
    cy, cx = h//2, w//2
    ring = rings(data)
    by = {}
    for i, x in enumerate(nodes):
        by.setdefault(ring.get(x["id"], 1), []).append(i)
    K = max(by or {1: []})
    room = {-1: (w-4)//2 if nodes else w-4, None: w//(2*K+2)-2}   # the centre half the width, a ring node its ring's share
    text = _box(data["center"], True, room[-1])
    x0 = max(0, cx-cells(text)//2)
    if x0+cells(text) > w:
        return None
    boxes[-1] = (cy, x0, x0+cells(text))
    labels = {i: _box(x, False, room[None]) for i, x in enumerate(nodes)}
    widest = max([cells(t) for t in labels.values()] or [4])
    ry, rx = (h/2-1)/(K+0.3), (w/2-widest/2-1)/(K+0.3)
    if ry < 1 or rx < 2:
        return None

    def free(row, a, b):
        return 0 <= row < h and a >= 0 and b <= w and all(owner[row][c] is None for c in range(max(0, a-1), min(w, b+1)))

    def claim(row, a, b, key):
        for c in range(a, b):
            owner[row][c] = key

    claim(cy, *boxes[-1][1:], "c")
    for k in sorted(by):
        members = by[k]
        for j, i in enumerate(members):
            n = cells(labels[i])
            placed = False
            for tries in range(24):   # around the ring, then a row in or out: bounded
                angle = 2*math.pi*(j+tries/24)/len(members)-math.pi/2+k*0.4
                row = round(cy+ry*k*math.sin(angle)) + (0, 1, -1)[tries % 3 if tries >= 12 else 0]
                a = round(cx+rx*k*math.cos(angle)-n/2)
                if free(row, a, a+n):
                    boxes[i] = (row, a, a+n)
                    claim(row, a, a+n, f"n{i}")
                    placed = True
                    break
            if not placed:
                return None
    index = {x["id"]: i for i, x in enumerate(nodes)}
    if data["center"]["id"]:
        index[data["center"]["id"]] = -1
    solid, dashed, corners = str(setting("solid") or "─│"), str(setting("dashed") or "┄┆"), str(setting("corners") or "┌┐└┘")
    paths = {}
    for j, e in enumerate(data["edges"]):
        if e["src"] not in index or e["dst"] not in index:
            continue
        hz, vt = (dashed if e["dashed"] else solid)[:2]
        (ya, a0, a1), (yb, b0, b1) = boxes[index[e["src"]]], boxes[index[e["dst"]]]
        xb = (b0+b1)//2
        cells_ = []
        if ya == yb:
            lo, hi = (a1, b0) if a1 <= b0 else (b1, a0)
            cells_ = [(ya, c, hz) for c in range(lo, hi)]
        else:
            down = yb > ya
            if a0 <= xb < a1:   # straight down or up from the label
                cells_ = [(r, xb, vt) for r in (range(ya+1, yb) if down else range(yb+1, ya))]
            else:
                right = xb >= a1
                cells_ = [(ya, c, hz) for c in (range(a1, xb) if right else range(xb+1, a0))]
                cells_.append((ya, xb, corners[(0 if not right else 1) + (0 if down else 2)]))
                cells_ += [(r, xb, vt) for r in (range(ya+1, yb) if down else range(yb+1, ya))]
        mine = []
        for r, c, ch in cells_:
            if 0 <= r < h and 0 <= c < w and owner[r][c] is None:
                grid[r][c], style[r][c], owner[r][c] = ch, "dim", f"e{j}"
                mine.append((r, c))
            elif 0 <= r < h and 0 <= c < w and str(owner[r][c]).startswith("e") and grid[r][c] in solid+dashed and ch in solid+dashed \
                    and (grid[r][c] in (solid[0], dashed[0])) != (ch in (solid[0], dashed[0])):
                grid[r][c] = "┼"   # a crossing: still the first edge's cell
        paths[j] = mine
    regions = []
    for i, (row, a, b) in boxes.items():
        node = data["center"] if i == -1 else nodes[i]
        t = text if i == -1 else labels[i]
        st = ("tone:"+voice) if i == -1 else _style(node, voice, sel == i)
        if i == -1 and sel == -1:
            st = "select"
        x = a
        for ch in t:
            if cells(ch) == 0 and x > a:   # a combining mark joins the cell before it (the text stays in its region)
                grid[row][x-1] += ch
                continue
            if x < w:
                grid[row][x], style[row][x] = ch, st
                x += 1
                if cells(ch) == 2 and x < w:
                    grid[row][x], style[row][x] = "", st
                    x += 1
        regions.append((row, a, b, f"node:{i}"))
    for j, cs in paths.items():
        for r, c in cs:   # runs of one row become one region
            if regions and regions[-1][3] == f"edge:{j}" and regions[-1][0] == r and regions[-1][2] == c:
                regions[-1] = (r, regions[-1][1], c+1, f"edge:{j}")
            else:
                regions.append((r, c, c+1, f"edge:{j}"))
    return Drawing([_row(grid[r], style[r]) for r in range(h)], regions, True)


def _row(chars, styles):
    pieces = []
    for ch, st in zip(chars, styles):
        if pieces and pieces[-1][1] == st:
            pieces[-1] = (pieces[-1][0]+ch, st)
        else:
            pieces.append((ch, st))
    return "".join(chars), pieces


def as_list(data, nodes, voice, w, h, sel=None):
    """The same things as lines: the centre, then each node by ring with its statements under it, each a region."""
    from lucytop.core.text import fit
    out, regions = [], []

    def add(text, st, action=None):
        if len(out) < h:
            if action:
                regions.append((len(out), 0, w, action))
            t = fit(text, w)
            out.append((t, [(t, st)]))

    add(_box(data["center"], True, w), "select" if sel == -1 else "tone:"+voice, "node:-1")
    ring = rings(data)
    names = {x["id"]: x["label"] for x in nodes}
    names[data["center"]["id"]] = data["center"]["label"]
    for i in sorted(range(len(nodes)), key=lambda i: ring.get(nodes[i]["id"], 1)):
        add("  "*ring.get(nodes[i]["id"], 1)+_box(nodes[i], False, w-2*ring.get(nodes[i]["id"], 1)-2), _style(nodes[i], voice, sel == i), f"node:{i}")
        for j, e in enumerate(data["edges"]):
            if e["src"] == nodes[i]["id"] and e["dst"] in names:
                add("  "*ring.get(nodes[i]["id"], 1)+"   "+(str(setting("dashed") or "┄")[0] if e["dashed"] else str(setting("solid") or "─")[0])
                    + f"{e['rel']}→ {names[e['dst']]}", "dim", f"edge:{j}")
    while len(out) < h:
        out.append(("", [("", "norm")]))
    return Drawing(out, regions, False)


def edge_words(data, j):
    """A statement in words (a click on its edge): "postgres listens on port 5432", with (unconfirmed) when dashed."""
    e = data["edges"][j]
    names = {x["id"]: x["label"] for x in data["nodes"]}
    names[data["center"]["id"]] = data["center"]["label"]
    said = mw._say(setting("edge_words"), src=names.get(e["src"], e["src"]), rel=str(e["rel"]).replace("_", " "),
                   dst=names.get(e["dst"], e["dst"]))
    return _plain(said+(str(setting("unconfirmed") or "") if e["dashed"] else ""))


# ---- the feed ------------------------------------------------------------------------------------------------------

class GraphFeed(mw.Feed):
    """The attention graph in the Mind window's left pane: read on its pool on mind events (coalesced), drawn for the
    region's size; selection and clicks only on what the last draw placed."""
    kind = "graph"
    patterns = ("mind.*", "stream.*", "focus.*", "journal.user", "episode.ended")
    verbs = ("open", "graph", "zoom", "window", "close")
    labels = {"open": "open", "graph": "card", "window": "⧉ Mermaid"}
    from_top = True

    def __init__(self, tmux=None, pane=None, voice=None):
        super().__init__(tmux, pane)
        import lucytop.knowledge.mind as lucy_mind
        self.voice = voice if voice in lucy_mind.VOICES else lucy_mind.VOICES[0]
        self.data = None
        self.sel = None        # the selected node (its index; -1 the centre)
        self.detail = None     # the node whose card shows (Enter, a double click)
        self.dirty = False
        self.drawing = None
        self._memo = None

    def load(self):
        data = build(self.voice)
        with self.lock:
            self.data = data
            if self.sel is not None and self.sel >= len(data["nodes"]):
                self.sel = self.detail = None
        self.error = None
        self.bump()
        return None

    def event(self, e):
        with self.lock:
            if self.dirty:
                return
            self.dirty = True
        self.pool.submit(self._refresh)

    def _refresh(self):
        with self.lock:
            self.dirty = False
        self.busy.start()
        try:
            self.load()
        except Exception as exc:
            self.fail(exc)
        finally:
            self.busy.stop()

    def set_voice(self, voice):
        if voice != self.voice:
            self.voice, self.sel, self.detail, self.data = voice, None, None, None
            self.event({})

    def set_detail(self, level):
        mw.Feed.set_detail(self, level)
        self.raw = False

    def head(self):
        return f"{mw.TITLES.get('mind', 'Mind')} · graph · {self.voice}"

    def node(self, i):
        if self.data is None or i is None:
            return None
        return self.data["center"] if i == -1 else (self.data["nodes"][i] if 0 <= i < len(self.data["nodes"]) else None)

    def lines(self, w):
        rows = max(1, int(self.body_rows))
        if self.data is None:
            return [("loading…", "dim")]
        if self.detail is not None:
            return self.card(w)
        key = (self.version, w, rows, self.sel, self.voice)
        if self._memo is None or self._memo[0] != key:
            self._memo = (key, draw(self.data, self.voice, w, rows, self.sel))
        self.drawing = self._memo[1]
        return self.drawing.rows

    def card(self, w):
        """Enter on a node: what it is, its trend, and its statements in words."""
        from lucytop.core.text import flow
        x = self.node(self.detail)
        if x is None:
            return [("that thing has left the graph · Esc returns", "dim")]
        out = [(t, "head") for t in flow(_box(x, self.detail == -1, None), w)]
        if x.get("text") and x.get("text") != x.get("label"):
            out += [(t, "norm") for t in flow(x["text"], w, lead="  ")]
        for j, e in enumerate(self.data["edges"]):
            if x.get("id") in (e["src"], e["dst"]):
                out += [(t, "dim") for t in flow(edge_words(self.data, j), w, lead="  ")]
        return out+[("", "norm"), (str(setting("card_back") or ""), "dim")]

    def window(self, got, body):
        self.start = 0
        return got[:body]

    def graph_regions(self, y0, x0):
        """The last draw's node and edge regions at the body's place: (row, col0, col1, "graph:node:i" | "graph:edge:j")."""
        if self.detail is not None or self.drawing is None:
            return []
        return [(y0+r, x0+a, x0+b, "graph:"+act) for r, a, b, act in self.drawing.regions]

    def click(self, arg, double):
        what, _, n = arg.partition(":")
        if what == "node":
            self.sel = int(n)
            if double:
                self.open()
        elif what == "edge" and self.data is not None and 0 <= int(n) < len(self.data["edges"]):
            self.message = (edge_words(self.data, int(n)), False)

    def pick(self, step):
        """↑↓: the next node (the centre first, then each by ring)."""
        if self.data is None:
            return
        order = [-1]+list(range(len(self.data["nodes"])))
        at = order.index(self.sel) if self.sel in order else -1 if step < 0 else 0
        self.sel = order[(at-step) % len(order)] if self.sel in order else order[0]

    def move(self, step):
        self.pick(1 if step > 0 else -1)

    def open(self):
        if self.sel is None:
            self.message = (str((lucy_config.get("ui.mind_window.steer") or {}).get("none") or ""), False)
        else:
            self.detail = self.sel

    def back(self):
        if self.detail is not None:
            self.detail = None
        else:
            self.sel = None

    def selected(self):
        """The selected node as the window's selection ({section, item}): steering acts on it by id and label."""
        x = self.node(self.sel)
        if x is None or not (x.get("id") or x.get("label")):
            return None
        return {"section": x.get("section") or "in_mind", "item": {"id": x.get("id"), "label": x.get("label"),
                                                                    "text": x.get("text") or x.get("label"), "kind": x.get("kind")}}

    def popout(self):
        """⧉: the Mermaid export, as the Mind pane (`--mind-pane mind`, drawn by leaf) in a new terminal window."""
        import lucytop.ui.popout as lucy_popout
        def job():
            try:
                self.message = (str(lucy_popout.open_view("mind:mind", self.head())), False)
            except Exception as exc:
                self.message = (mw.lucy_plain.say(exc, "mind"), True)
            self.bump()
        self.pool.submit(job)
