"""Track K: the Mind window (ui/mindwindow.py): the live bus feed (fnmatch topic filter, held scroll, masked payloads,
Enter for the full JSON), the Event bus row's live feed in the leaf pane, and MCP read_pane's off-screen keys."""
import curses
import json
import threading
from unittest import mock

import lucytop.core.keys as keys
import lucytop.lucy.mcp as lucy_mcp
import lucytop.plane.store as store
import lucytop.ui.leafpane as leafpane
import lucytop.ui.mindwindow as mw

SECRET = "sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123456789"


def events_from(*items):
    """A subscribe() stand-in: yields the given events, then ends (as a stopped subscription does)."""
    seen = []
    def subscribe(patterns, after=None, stop=None, **kw):
        seen.append((list(patterns), after))
        yield from items
    subscribe.seen = seen
    return subscribe


def ev(i, topic, payload, source="collector"):
    return {"id": i, "at": 1_700_000_000+i, "topic": topic, "source": source, "payload": payload}


def body(feed, h=20, w=120):
    return "\n".join(mw.text(feed, h, w))


def test_bus_feed_live_filter_and_mask():
    with store.connect() as db:
        store.publish(db, "settings.changed", "control", {"key": "ui.leaf.debounce_ms"})
    feed = mw.BusFeed(tmux=lambda *a: "Mind" if a[0] == "display-message" else "", pane="%9")   # in main:Mind
    sub = events_from(ev(100, "mind.share", {"from": "lucy", "note": f"token {SECRET}"}),
                      ev(101, "task.done", {"run": "r1"}), ev(102, "mind.working_set", {"voice": "luke"}))
    mw.run(feed, threading.Event(), sub)
    assert sub.seen[0][0] == ["*"] and isinstance(sub.seen[0][1], int)   # from the newest id: the backlog came from the store
    text = body(feed)
    assert "settings.changed" in text and "mind.share" in text and "task.done" in text   # one line per event, oldest first
    assert SECRET not in text and "[redacted]" in text                                    # payloads masked
    assert text.index("settings.changed") < text.index("task.done")
    line = next(l for l in mw.text(feed, 20, 120) if "task.done" in l)
    assert line.startswith(mw._clock(1_700_000_101)) and "· collector ·" in line and '{"run":"r1"}' in line
    # / sets the fnmatch topic filter, typed in the pane
    feed.key("/")
    assert feed.input == "*"
    for ch in ["\x7f"]+list("mind.*"):
        feed.key(ch)
    feed.key("\n")
    text = body(feed)
    assert "filter mind.*" in text and "mind.share" in text and "mind.working_set" in text and "task.done" not in text
    # Space pauses the scroll: new events wait (counted) until Space again
    feed.key(" ")
    feed.event(ev(103, "mind.share", {"from": "luke"}))
    assert "HELD" in body(feed) and "+1 new" in body(feed) and body(feed).count("mind.share") == 1
    feed.key(" ")
    assert "HELD" not in body(feed) and body(feed).count("mind.share") == 2
    # z and c go to tmux on this pane (zoom, close it alone), off the curses thread
    calls = []
    feed.tmux = lambda *a: calls.append(a) or ("Mind" if a[0] == "display-message" else "")
    feed.key("z")
    feed.key("c")
    feed.pool.shutdown(wait=True)
    assert calls == [("resize-pane", "-Z", "-t", "%9"), ("display-message", "-p", "-t", "%9", "#{window_name}"),
                     ("kill-pane", "-t", "%9")]
    assert keys.lookup("mind", "z") == "zoom" and keys.lookup("mind", "c") == "close" and keys.lookup("mind", "/") == "find"


def test_bus_feed_enter_shows_json():
    feed = mw.BusFeed(tmux=lambda *a: "", pane="")
    mw.run(feed, threading.Event(), events_from(ev(1, "a.one", {"n": 1}), ev(2, "b.two", {"secret": f"pw {SECRET}", "deep": {"x": [1, 2]}})))
    feed.key("\n")                       # Enter with nothing selected: the newest event
    text = body(feed, 30)
    assert "#2 · full JSON (masked)" in text and SECRET not in text
    shown = text[text.index("{"):text.rindex("}")+1]
    got = json.loads(shown)
    assert got["topic"] == "b.two" and got["payload"]["deep"] == {"x": [1, 2]} and "[redacted]" in got["payload"]["secret"]
    feed.key("\x1b")                     # Esc returns to the feed, the selection kept
    assert "full JSON" not in body(feed) and feed.sel == 2
    feed.key(curses.KEY_UP)
    feed.key("\n")
    assert '"topic": "a.one"' in body(feed, 30)
    feed.key("\x1b")
    feed.key("\x1b")                     # Esc again: follow the newest
    assert feed.sel is None


def test_event_bus_row_opens_live_feed():
    import lucytop.ui.console as console
    import lucytop.ui.sections.running as running
    got = running.SECTION.step("open", "bus").result()
    assert isinstance(got, leafpane.Live) and got.argv[-2:] == ["--mind-pane", "bus"]
    assert got.argv[1].endswith("lucytop.py")
    # the console hands it to its leaf pane (a live command, not the 200-event snapshot document)
    leaf = mock.Mock()
    sec = mock.Mock(index=1, rows=lambda data: ["bus"], lines=lambda *a: [])
    sec.name = "Running"
    sec.needs_confirm = lambda verb, key: False
    sec.act.return_value = running.SECTION.step("open", "bus")
    con = console.Console(pool=mock.Mock(submit=lambda fn: mock.Mock(done=lambda: False)), tmux=lambda *a: "",
                          sections=[sec], leaf=leaf, pane="")
    con.data[1], con.rowkeys[1], con.sel[1] = {}, ["bus"], "bus"
    con._act("open", "\n")
    con.tick()
    leaf.live.assert_called_once()
    assert leaf.live.call_args.args[0][-2:] == ["--mind-pane", "bus"] and "live in the leaf pane" in con.message[0]
    # Leaf.live respawns the pane with that command, on its own thread
    calls = []
    lf = leafpane.Leaf(tmux=lambda *a, **k: calls.append(a) or "%7")
    lf.live(got.argv, got.label).join(2)
    assert calls[-1][:3] == ("respawn-pane", "-k", "-t") and list(calls[-1][-2:]) == ["--mind-pane", "bus"]
    assert lf.shown == "live:the event bus feed"


def test_read_pane_mind_thoughts_bus():
    with store.connect() as db:
        store.publish(db, "mind.share", "librarian", {"from": "lucy", "to": "luke"})
    calls = []
    def tmux(*a):
        calls.append(a)
        return ""
    with mock.patch.object(lucy_mcp, "tmux", side_effect=tmux):
        heads = {"mind": "Mind · state of mind", "thoughts": "Thoughts · stream", "bus": "Bus · live events"}
        for key, head in heads.items():
            got = lucy_mcp.read_pane(key, 20)
            assert got.lstrip().startswith(head), (key, got[:200])
        assert "mind.share" in lucy_mcp.read_pane("bus", 20)
        assert not [c for c in calls if c[0] in ("capture-pane", "send-keys")]      # off-screen, never the pane
        listed = lucy_mcp.layout()
        for key in ("mind", "thoughts", "bus"):
            assert f"\n{key}: (not open) (Mind window" in listed
            assert lucy_mcp.dashboard_key(key, ["z"]).startswith("Error")             # read-only: no keys
            assert lucy_mcp.dashboard_click(key, "x").startswith("Error")
    assert not [c for c in calls if c[0] == "send-keys"]


def test_knowledge_mind_window_row_opens_it():
    import lucytop.ui.sources as sources
    spawned = []
    said = sources.open_mind_window(spawn=lambda argv, **kw: spawned.append(argv))
    assert spawned and spawned[0][-1] == "--mind-window" and "F10" in said
    with mock.patch("lucytop.ui.control.tmux_call", return_value=f"{mw.TITLES['mind']}\n{mw.TITLES['bus']}"):
        assert sources.mind_window() == {"open": True, "panes": ["mind", "bus"], "key": "F10"}
    with mock.patch("lucytop.ui.control.tmux_call", side_effect=RuntimeError("no window")):
        assert sources.mind_window()["open"] is False


# ---- the Mind pane: a Mermaid slice drawn by leaf (owner: "need it in terminal, ... mainly for the mind graph")
import lucytop.core.config as lucy_config  # noqa: E402
import lucytop.knowledge.mind as lucy_mind  # noqa: E402

LONG = "a very long narrative about the database server that would never fit"


def small_mind():
    """lucy holds postgres and its port, luke the port and an idea: the port is shared."""
    state = store.open_db()
    m = lucy_mind.Mind(state=state)
    m.node("process:42", "process", "postgres (pid 42)")
    m.node("port:tcp:5432", "port", "port 5432/tcp")
    m.node("idea:slow", "idea", LONG)
    m.node("entity:other", "entity", "other thing")
    m.edge("process:42", "port:tcp:5432", "listens_on", "collector")                                  # a trusted fact
    m.edge("process:42", "idea:slow", "statement", "voice", created_by="luke", rel="slows_down", status="hypothesis",
           confidence=0.6)
    m.edge("idea:slow", "entity:other", "similar", "librarian", created_by="librarian", weight=0.9)   # similarity
    m.inject("lucy", ["process:42", "port:tcp:5432"])
    m.inject("luke", ["port:tcp:5432", "idea:slow"])
    m.db.commit()
    m.close()
    state.close()


def slice_view(**kw):
    db = lucy_mind.read_only()
    try:
        return mw.mind_slice(db, **kw)
    finally:
        db.close()


def test_mind_view_slice_and_subgraphs():
    small_mind()
    title, nodes, edges, groups = slice_view(voice="lucy")
    assert title == "lucy's working set" and {n["id"] for n in nodes} == {"process:42", "port:tcp:5432"}  # a slice, never all
    assert groups == {"process:42": "lucy", "port:tcp:5432": "shared"}
    _, luke, _, groups = slice_view(voice="luke")
    assert groups["idea:slow"] == "luke" and groups["port:tcp:5432"] == "shared"
    text = mw.mind_view(voice="luke")
    block = text[text.index("```mermaid"):text.index("```", text.index("```mermaid")+3)]
    assert "subgraph Luke" in block and "subgraph Shared" in block and "subgraph Lucy" not in block
    assert '["port 5432/tcp"]' in block and LONG not in block and '["idea:slow"]' in block   # too long: the id
    assert all(len(l.split('["', 1)[1].rstrip('"]')) <= 24 for l in block.splitlines() if '["' in l)
    assert "## Working sets" in text and "lucy · working set" in text
    path = mw.write_mind_view("lucy")
    assert path.name == "mind-window.md" and oct(path.stat().st_mode & 0o777) == "0o600"


def test_mind_view_edge_styles(monkeypatch):
    small_mind()
    real = lucy_config.get
    monkeypatch.setattr(lucy_config, "get", lambda key: 2 if key == "mind.graph_depth" else real(key))
    _, nodes, edges, groups = slice_view(focus="postgres")
    block = mw.mermaid_slice(nodes, edges, groups)
    assert "-->|listens_on|" in block                                     # a trusted fact: solid
    assert "-.->|slows_down|" in block                                    # a hypothesis: dashed
    assert "-.->|similar|" in block                                       # similarity: dashed
    assert "-->|slows_down|" not in block and "-->|similar|" not in block


def test_mind_view_falls_back_to_adjacency(monkeypatch):
    small_mind()
    real = lucy_config.get
    monkeypatch.setattr(lucy_config, "get", lambda key: {"nodes": 40, "edges": 1} if key == "mind.graph_max_draw" else real(key))
    text = mw.mind_view(focus="postgres")
    assert "```mermaid" not in text and "Too big to draw" in text
    assert "- postgres (pid 42) —listens_on→ port 5432/tcp" in text
    assert "- postgres (pid 42) ┄slows_down→ idea:slow" in text


def test_mind_focus_ego_graph():
    small_mind()
    title, nodes, _, _ = slice_view(focus="postgres")        # a name: the label containing it
    assert title.startswith("around postgres (pid 42)") and "1 hop" in title
    assert {n["id"] for n in nodes} == {"process:42", "port:tcp:5432", "idea:slow"}   # depth mind.graph_depth (1)
    assert "entity:other" not in {n["id"] for n in nodes}
    assert slice_view(focus="nothing-like-it")[1] == []
    # f in the pane: the focus is kept in views/mind-focus.json and mind.focus is published (every Mind view rewrites)
    feed = mw.MindFeed(tmux=lambda *a: "", pane="", draw=False)
    feed.load()
    feed.key("f")
    for ch in "port:tcp:5432":
        feed.key(ch)
    assert "f focus on: port:tcp:5432" in mw.text(feed, 10, 120)[-1]
    feed.key("\n")
    feed.pool.shutdown(wait=True)
    assert mw.read_focus()["focus"] == "port:tcp:5432" and feed.focus == "port:tcp:5432"
    assert "focus port:tcp:5432" in mw.text(feed, 10, 120)[0]
    with store.connect() as db:
        assert db.execute("SELECT payload FROM events WHERE topic='mind.focus'").fetchone()[0] == '{"focus": "port:tcp:5432"}'
    assert "around port 5432/tcp" in mw.mind_view()                       # the writer reads the focus state
    mw.write_focus(None)
    assert "working set" in mw.mind_view().splitlines()[0]
    # leaf draws the Mermaid in the terminal (plain), bounded; without leaf the Markdown shows
    ran = []
    got = mw.leaf_plain("/x.md", 80, which=lambda n: "/bin/leaf",
                        run=lambda argv, **kw: ran.append((argv, kw)) or mock.Mock(returncode=0, stdout="┌─┐"))
    assert got == "┌─┐" and ran[0][0] == ["/bin/leaf", "--inline", "plain:80", "/x.md"] and ran[0][1]["timeout"] > 0
    assert mw.leaf_plain("/x.md", 80, which=lambda n: None) is None


def test_close_only_in_the_mind_window_never_the_leaf():
    """Seam 5 R-1: the bus feed in Control's leaf (or anywhere outside main:Mind, or when tmux cannot tell) never kills
    its pane on c, and its hint does not offer c."""
    for window in ("Control", None):
        calls = []

        def tmux(*a, window=window):
            calls.append(a)
            if window is None:
                raise RuntimeError("tmux: no server")
            return window if a[0] == "display-message" else ""
        feed = mw.BusFeed(tmux=tmux, pane="%4")
        mw.run(feed, threading.Event(), events_from(ev(1, "a.one", {"n": 1})))
        assert feed.closable is False and "c close" not in body(feed)
        feed.closable = None   # even before the check ran, c checks first
        feed.key("c")
        feed.pool.shutdown(wait=True)
        assert not any(a[0] == "kill-pane" for a in calls), calls
        assert "only in the Mind window" in body(feed)


# ---- owner beta B14/B16: the Mind window's click map (rows, footer hints) and the wheel
def center(region):
    row, c0, c1, _ = region
    return ("mouse", 0, (c0+c1-1)//2, row)


def test_mind_window_click_map_every_region_has_a_handler():
    for kind in mw.KINDS:
        feed = mw.make(kind, tmux=lambda *a: "Mind" if a[0] == "display-message" else "", pane="%9")
        if kind == "bus":
            mw.run(feed, threading.Event(), events_from(ev(1, "a.one", {}), ev(2, "b.two", {})))
        body(feed, 20, 120)
        regions = feed.click_map()
        assert {a for *_, a in regions if a.startswith("key:")} >= {"key:F1", "key:z", "key:Space"}, kind
        for row, c0, c1, action in regions:
            kind_, _, arg = action.partition(":")
            assert kind_ in ("row", "key") and 0 <= row < 20 and c0 < c1, action
            if kind_ == "key":
                assert arg == "F1" or keys.lookup("mind", {"Enter": "\n", "Esc": "\x1b", "Space": " "}.get(arg, arg)), arg
        assert any(a.startswith("row:") for *_, a in regions) == (kind == "bus"), kind
        feed.close()


def test_bus_row_click_selects_and_double_click_opens_json():
    feed = mw.BusFeed(tmux=lambda *a: "", pane="")
    mw.run(feed, threading.Event(), events_from(ev(1, "a.one", {"n": 1}), ev(2, "b.two", {"n": 2})))
    body(feed, 20, 120)
    first = next(r for r in feed.click_map() if r[3] == "row:0")
    feed.key(center(first))
    assert feed.sel == 1 and feed.detail is None
    feed.key(center(first))                      # the second click on it: Enter
    assert feed.detail is not None and '"topic": "a.one"' in body(feed, 30, 120)
    esc = next(r for r in feed.click_map() if r[3] == "key:Esc")
    feed.key(center(esc))
    assert feed.detail is None
    body(feed, 20, 120)
    hold = next(r for r in feed.click_map() if r[3] == "key:Space")
    feed.key(center(hold))
    assert feed.held is not None
    body(feed, 20, 120)
    find = next(r for r in feed.click_map() if r[3] == "key:/")
    feed.key(center(find))
    assert feed.input == "*"
    feed.key(("mouse", 0, 3, 19))               # a click while the filter line is open: nothing
    assert feed.input == "*"


def test_mind_pane_hints_focus_and_zoom_run_their_keys():
    calls = []
    feed = mw.MindFeed(tmux=lambda *a: calls.append(a) or "", pane="%3", draw=False)
    body(feed, 20, 120)
    f = next(r for r in feed.click_map() if r[3] == "key:f")
    feed.key(center(f))
    assert feed.typing == "focus" and feed.input == ""
    feed.key("\x1b")
    body(feed, 20, 120)
    z = next(r for r in feed.click_map() if r[3] == "key:z")
    feed.key(center(z))
    feed.pool.submit(lambda: None).result(5)
    assert ("resize-pane", "-Z", "-t", "%3") in calls
    feed.close()


def test_wheel_scrolls_a_feed():
    feed = mw.ThoughtsFeed(tmux=lambda *a: "", pane="")
    feed.items.extend(f"line {i}" for i in range(100))
    body(feed, 20, 120)
    feed.key(("mouse", 64, 5, 5))
    assert feed.offset == 3
    feed.key(("mouse", 65, 5, 5))
    assert feed.offset == 0
    assert "c close" not in body(feed) or feed.closable is not False
