"""Plan 44 T7: the attention graph (ui/mindgraph.py) in the Mind window's left pane: every node and edge is a click
region, and the drawing is bounded at mind.graph_nodes (the list past mind.graph_max_draw)."""
import pytest

import lucytop.core.config as lucy_config
import lucytop.knowledge.mind as lucy_mind
import lucytop.knowledge.mind.api as ideas_api
import lucytop.plane.store as store
import lucytop.ui.mindgraph as mg
import lucytop.ui.mindwindow as mw
from tests import graph_help


def small_mind(n=5, name="thing"):
    """lucy holds n ideas, her focus (mind.now) the first: a chain of support and one similarity back to the first; a thing too."""
    state = store.open_db()
    m = lucy_mind.Mind(state=state)
    ids = [graph_help.idea(state, f"The {name} number {w} may be slow", about=f"entity:t{i}") for i, w in enumerate(("one", "two", "three", "four", "five")[:n])]
    with state:
        for a, b in zip(ids, ids[1:]):
            ideas_api.link(state, a[7:], "supports", b[7:], src="session:lucy")
        ideas_api.link(state, ids[-1][7:], "similar", ids[0][7:], src="librarian:mind")
    m.node("entity:t9", "entity", "a thing of the machine")
    m.inject("lucy", [*ids, "entity:t9"])
    m.set_now("lucy", "The thing one may be slow", ids[0], "owner")
    m.close()
    state.close()
    return ids


@pytest.mark.parametrize("h, w, name", [pytest.param(h, w, "thing", id=f"{h}-{w}") for h, w in ((55, 200), (40, 120), (40, 80))]+[
                                        pytest.param(40, 120, "bad\x1b[31m\x00e\u0301", id="40-120-control")])
def test_every_node_and_edge_is_a_click_region(h, w, name):
    """m shows the graph (built on its pool): the focus and each thing in mind is a node region, each statement an edge
    region; a click on a node selects it (the window's selection, what f + - ? act on), on an edge says its statement.
    Control characters in a label never reach curses (a NUL would kill the window, an ESC shift the regions)."""
    ids = small_mind(name=name)
    win = mw.make(mw.LAYOUT, tmux=lambda *a: "", pane="")
    try:
        win.presence_reads = False
        win.load()
        win.legend = False
        win.key("m")
        for f in (win, *win.closeables()):
            f.pool.submit(lambda: None).result()
        rows = win.render(h, w)
        data = win.atlas.data
        assert {n["id"] for n in data["nodes"]} | {data["center"]["id"]} == set(ids)   # ideas only
        assert not any(ch in text for text, _ in rows+[(mg._box({"label": name, "glyph": "●"}), "")] for ch in "\x00\x1b")
        got = {a for _, _, _, a in win.click_map() if a.startswith("graph:")}
        assert got == {f"graph:node:{i}" for i in range(-1, len(data["nodes"]))} | {f"graph:edge:{j}" for j in range(len(data["edges"]))}
        assert len(data["edges"]) >= 4 and win.atlas.drawing.drawn
        node = next(r for r in win.click_map() if r[3] == "graph:node:0")
        win.key(("click", 0, node[1], node[0]))
        assert win.selection()["item"]["id"] == data["nodes"][0]["id"]
        edge = next(r for r in win.click_map() if r[3] == "graph:edge:0")
        win.key(("click", 0, edge[1], edge[0]))
        assert win.atlas.message[0] == mg.edge_words(data, 0)
        win.key("m")
        assert win.pane_feed("attention") is win.feeds["attention"]   # m again: the card
    finally:
        win.close()


@pytest.mark.parametrize("n", ["within", "past"])
def test_draw_is_bounded_at_graph_nodes(n, monkeypatch):
    """However much is in mind, build keeps mind.graph_nodes things (the focus with them) and a draw places at most that
    many nodes, exactly the body's rows; past mind.graph_max_draw the same things are listed, each still a region."""
    cap = int(lucy_config.get("mind.graph_nodes"))
    count = 5 if n == "within" else 3*cap
    nodes = [{"id": f"x{i}", "label": f"thing {i}", "kind": "fact", "glyph": "●", "trend": "", "section": "in_mind"} for i in range(count)]
    import lucytop.knowledge.attention as lucy_attention
    monkeypatch.setattr(lucy_attention, "attention", lambda *a, **k: type("A", (), {"as_dict": lambda self: {"in_mind": nodes}})())
    data = mg.build("lucy")
    assert len(data["nodes"]) == min(count, cap-1)
    data["center"], data["nodes"] = {"id": "x0", "label": "thing 0"}, data["nodes"][1:]   # the focus is the first
    data["edges"] = [{"src": f"x{i}", "dst": f"x{i+1}", "rel": "part of", "dashed": i % 2 == 1} for i in range(len(data["nodes"]))]
    drawing = mg.draw(data, "lucy", 100, 30)
    regions = [a for _, _, _, a in drawing.regions]
    assert len(drawing.rows) == 30 and drawing.drawn == (n == "within")
    assert len({a for a in regions if a.startswith("node:")}) <= cap
    if n == "within":
        assert {a for a in regions if a.startswith("edge:")} == {f"edge:{j}" for j in range(len(data["edges"]))}


def test_two_ideas_about_the_same_thing_are_joined_by_it():
    state = store.open_db()
    m = lucy_mind.Mind(state=state)
    m.node("job:storage", "entity", "storage")
    ids = [graph_help.idea(state, t, about="job:storage") for t in ("The disk fills up at night", "The backup keeps too many copies")]
    m.inject("lucy", ids)
    m.close()
    state.close()
    (edge,) = mg.build("lucy")["edges"]
    assert {edge["src"], edge["dst"]} == set(ids) and edge["rel"] == "both about storage" and edge["dashed"]
