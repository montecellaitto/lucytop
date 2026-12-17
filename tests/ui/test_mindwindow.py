"""Track K: the Mind window (ui/mindwindow.py): the live bus feed (fnmatch topic filter, held scroll, masked payloads,
Enter for the full JSON), the Event bus row's live feed in the leaf pane, and MCP read_pane's off-screen keys."""
import curses
import json
import threading

import pytest
from unittest import mock

import lucytop.core.keys as keys
import lucytop.lucy.mcp as lucy_mcp
import lucytop.plane.store as store
import lucytop.ui.leafpane as leafpane
import lucytop.ui.mindwindow as mw
import lucytop.knowledge.mind.api as ideas_api
from tests.graph_help import guess, idea, set_memory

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
    sub = events_from(ev(100, "mind.other", {"from": "lucy", "note": f"token {SECRET}"}),
                      ev(101, "task.done", {"run": "r1"}), ev(102, "mind.focus", {"voice": "luke"}))
    mw.run(feed, threading.Event(), sub)
    assert sub.seen[0][0] == ["*"] and isinstance(sub.seen[0][1], int)   # from the newest id: the backlog came from the store
    assert "setting ui.leaf.debounce_ms changed" not in body(feed)       # a raw collector event: hidden
    feed.key("*")                                                         # *: every kind but the chat-hidden ones
    text = body(feed)
    assert "setting ui.leaf.debounce_ms changed" not in text              # a raw collector event: never in the chat
    assert "mind.other" in text and "task.done" in text                   # no narrator says more: the topic, never its JSON
    assert SECRET not in text and "{" not in text
    assert text.index("mind.other") < text.index("task.done")             # oldest first
    feed.raw = True
    raw = body(feed)
    assert '"run":"r1"' in raw and SECRET not in raw and "[redacted]" in raw   # the raw view has the payload, masked
    feed.raw = False
    # / sets the fnmatch topic filter, typed in the pane
    feed.key("/")
    assert feed.input == "*"
    for ch in ["\x7f"]+list("mind.*"):
        feed.key(ch)
    feed.key("\n")
    text = body(feed)
    assert "topic mind.*" in text and "mind.other" in text and "focus cleared" in text and "task.done" not in text
    # Space pauses the scroll: new events wait (counted) until Space again
    feed.key(" ")
    feed.event(ev(103, "mind.other", {"from": "luke"}))
    assert "HELD" in body(feed) and "+1 new" in body(feed) and body(feed).count("mind.other") == 1
    feed.key(" ")
    assert "HELD" not in body(feed) and "mind.other × 2" in body(feed)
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
    feed.key("*")                        # unknown topics are kind other: shown with every event
    feed.key("\n")                       # Enter with nothing selected: the newest event
    text = body(feed, 30)
    assert "#2 · Event · " in text and SECRET not in text and "b.two · " in text   # the raw topic only here
    shown = text[text.index("\n{")+1:text.rindex("}")+1]
    got = json.loads(shown)
    assert got["topic"] == "b.two" and got["payload"]["deep"] == {"x": [1, 2]} and "[redacted]" in got["payload"]["secret"]
    feed.key("\x1b")                     # Esc returns to the feed, the selection kept
    assert "full JSON" not in body(feed) and feed.sel == feed.groups()[-1]["id"]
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
    spawn = next(c for c in calls if c[0] == "respawn-pane")   # then the leaf's local flag is cleared (a live view)
    assert spawn[:3] == ("respawn-pane", "-k", "-t") and list(spawn[-2:]) == ["--mind-pane", "bus"]
    assert lf.shown == "live:the event bus feed"


def test_read_pane_mind_thoughts_bus():
    with store.connect() as db:
        store.publish(db, "mind.share", "librarian", {"from": "lucy", "to": "luke"})
        store.publish(db, "task.finished", "task", {"name": "log_summary", "state": "done"})
    calls = []
    def tmux(*a):
        calls.append(a)
        return ""
    with mock.patch.object(lucy_mcp, "tmux", side_effect=tmux):
        heads = {"mind": "Mind · state of mind", "thoughts": "Thoughts · stream", "bus": "Bus · live events"}
        for key, head in heads.items():
            got = lucy_mcp.read_pane(key, 20)
            assert got.lstrip().startswith(head), (key, got[:200])
        assert "log_summary done" in lucy_mcp.read_pane("bus", 20)
        whole = lucy_mcp.read_pane("window", 30)                                      # plan 44 T2: the whole view
        names = [mw._say(mw.setting("titles")[k], name="Lucy") for k in mw.PANES]
        assert all(n in whole for n in names) and [whole.index(n) for n in names] == sorted(whole.index(n) for n in names)
        assert not [c for c in calls if c[0] in ("capture-pane", "send-keys")]      # off-screen, never the pane
        listed = lucy_mcp.layout()
        for key in ("window", "mind", "thoughts", "bus"):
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
import lucytop.knowledge.mind.thoughts as lucy_thoughts  # noqa: E402
import lucytop.knowledge.monologue as lucy_monologue  # noqa: E402

LONG = "a very long narrative about the database server that would never fit"


def small_mind():
    """lucy holds what she thinks of postgres and of its port, luke the port and an idea of his own: the port is shared."""
    state = store.open_db()
    m = lucy_mind.Mind(state=state)
    m.node("process:42", "process", "postgres (pid 42)")
    m.node("port:tcp:5432", "port", "port 5432/tcp")
    m.node("entity:other", "entity", "other thing")
    m.edge("process:42", "port:tcp:5432", "listens_on", "collector")                                  # a trusted fact
    m.node("term:slow", "term", LONG)
    m.edge("process:42", "term:slow", "statement", "voice", created_by="luke", rel="slows_down", status="hypothesis",
           confidence=0.6)
    m.edge("term:slow", "entity:other", "similar", "librarian", created_by="librarian", weight=0.9)   # similarity
    pg, port, slow = (idea(state, t, about=a) for t, a in (("The database restarts at night", "process:42"), ("The port is shared by two apps", "port:tcp:5432"),
                                                          (LONG, "entity:other")))
    with state:
        ideas_api.link(state, pg[7:], "supports", port[7:], src="session:lucy")
        ideas_api.link(state, slow[7:], "similar", port[7:], src="session:luke")
    m.inject("lucy", [pg, port])
    m.inject("luke", [port, slow])
    m.close()
    state.close()
    return pg, port, slow


def slice_view(**kw):
    db = lucy_mind.read_only()
    try:
        return mw.mind_slice(db, **kw)
    finally:
        db.close()


def test_mind_view_slice_and_subgraphs():
    pg, port, slow = small_mind()
    title, nodes, edges, groups = slice_view(voice="lucy")
    assert title == "lucy's working set" and {n["id"] for n in nodes} == {pg, port}   # ideas only, never a thing
    assert groups == {pg: "lucy", port: "shared"}
    _, luke, _, groups = slice_view(voice="luke")
    assert groups[slow] == "luke" and groups[port] == "shared"
    def block_of(text):
        return text[text.index("```mermaid"):text.index("```", text.index("```mermaid")+3)]
    block = block_of(mw.mind_view(voice="luke"))
    assert "subgraph" not in block                                        # flat by default (mind.graph_subgraphs)
    real = lucy_config.get
    with mock.patch.object(lucy_config, "get", lambda key, *d: True if key == "mind.graph_subgraphs" else real(key, *d)):
        text = mw.mind_view(voice="luke")
    block = block_of(text)
    assert "subgraph Luke" in block and "subgraph Shared" in block and "subgraph Lucy" not in block
    assert '["The port is s…"]' in block and LONG not in block and '["a very long n…"]' in block   # too long: cut
    assert all(len(l.split('["', 1)[1].rstrip('"]')) <= 14 for l in block.splitlines() if '["' in l)
    assert "## Working sets" in text and "lucy · 2 held" in text and "- The port is shared by two a…" in text
    path = mw.write_mind_view("lucy")
    assert path.name == "mind-window.md" and oct(path.stat().st_mode & 0o777) == "0o600"


def test_mind_view_edge_styles(monkeypatch):
    small_mind()
    real = lucy_config.get
    monkeypatch.setattr(lucy_config, "get", lambda key, *d: 2 if key == "mind.graph_depth" else real(key, *d))
    _, nodes, edges, groups = slice_view(focus="postgres")
    block = mw.mermaid_slice(nodes, edges, groups)
    assert "-->|listens_on|" in block                                     # a trusted fact: solid
    assert "-.->|slows_down|" in block                                    # a hypothesis: dashed
    assert "-.->|similar|" in block                                       # similarity: dashed
    assert "-->|slows_down|" not in block and "-->|similar|" not in block


def test_mind_view_falls_back_to_adjacency(monkeypatch):
    small_mind()
    real = lucy_config.get
    monkeypatch.setattr(lucy_config, "get", lambda key, *d: {"nodes": 40, "edges": 1} if key == "mind.graph_max_draw" else real(key, *d))
    text = mw.mind_view(focus="postgres")
    assert "```mermaid" not in text and "Too big to draw" in text
    assert "- postgres (pid 42) —listens_on→ port 5432/tcp" in text
    assert "- postgres (pid 42) ┄slows_down→ a very long narrative about…" in text   # list labels: twice as long


def test_mind_focus_ego_graph():
    pg, _, _ = small_mind()
    title, nodes, _, _ = slice_view(focus="postgres")        # a name: the label containing it
    assert title.startswith("around postgres (pid 42)") and "1 hop" in title
    assert {n["id"] for n in nodes} == {"process:42", "port:tcp:5432", "term:slow", pg}   # depth mind.graph_depth (1)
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


# ---- beta round 1, B1/B2 (owner: "issues with the mermaid render", "over verbosity in the mind section"): the drawing is
# measured against the pane before it shows, never wrapped; past the limits the slice is listed; one line per row.

def framed(*rows, width=None):
    """leaf's plain output for a drawing: the ┌─ mermaid ─┐ frame around rows."""
    inner = max(len(r) for r in rows) if width is None else width
    return "\n".join(["┌─ mermaid "+"─"*(inner-8)+"┐"]+[f"│ {r:<{inner}} │" for r in rows]+["└"+"─"*(inner+2)+"┘"])+"\n"


def test_labels_are_short():
    assert mw.label({"id": "process:42", "label": "postgres (pid 42)"}, 14) == "postgres"           # the parenthesis first
    assert mw.label({"id": "process:42", "label": "postgres (pid 42)"}, 24) == "postgres (pid 42)"  # it fits: kept whole
    got = mw.label({"id": "idea:slow", "label": LONG}, 14)
    assert len(got) <= 14 and got.endswith("…") and got.startswith("a very")
    assert mw.label({"id": "port:tcp:1", "label": ""}, 14) == "port:tcp:1"                          # no narrative: the id
    assert mw.relation({"rel": "listens_on_forever"}, 10) == "listens_o…"


def test_draw_graph_measures_before_showing():
    small = framed("┌──────┐", "│ pg   │", "└──────┘")
    lines, why = mw.draw_graph("flowchart LR", 40, 10, leaf=lambda path, width: small)
    assert lines == ["┌──────┐", "│ pg   │", "└──────┘"] and why == ""                   # the frame is taken off
    wide = framed("x"*70)
    assert mw.draw_graph("flowchart LR", 60, 10, leaf=lambda p, w: wide) == (None, "it needs 70 columns, the pane has 60")
    tall = framed(*["│"]*12)
    assert mw.draw_graph("flowchart LR", 60, 10, leaf=lambda p, w: tall) == (None, "it needs 12 rows, 10 free")
    refused = "┌─ mermaid · not rendered, needs 86 columns, has 64 ┐\n│ 1│ flowchart LR │\n└──┴──┘\n"
    assert mw.draw_graph("flowchart LR", 60, 10, leaf=lambda p, w: refused) == (None, "it needs 82 columns, the pane has 60")
    assert mw.draw_graph("flowchart LR", 60, 10, leaf=lambda p, w: None)[0] is None          # no leaf
    assert mw.draw_graph("flowchart LR", 60, 2, leaf=lambda p, w: small)[0] is None          # no room at all
    asked = []
    mw.draw_graph("flowchart LR", 60, 10, leaf=lambda p, w: asked.append(w) or small)
    assert asked == [64]                                                                     # room for leaf's own frame
    assert mw.cells("ab界") == 4 and mw.fit_cells("界界界", 4) == "界…"


def test_pane_fits_every_width_and_falls_back():
    small_mind()
    for width in (60, 90, 130):
        wide = framed("x"*(width+1))
        got = mw.pane_lines(focus="postgres", width=width, rows=40, leaf=lambda p, w: wide)
        assert all(mw.cells(x) <= width for x in got), width                        # never wider than the pane
        assert any(x.startswith("as a list: it needs") for x in got) and mw.LEGEND not in got
        assert any("┄slows_down→" in x for x in got)
    fits = framed("┌───┐", "│ a │", "└───┘")
    got = mw.pane_lines(focus="postgres", width=90, rows=40, leaf=lambda p, w: fits)
    assert got[0].startswith("around postgres (pid 42) · 1 hop(s) · 4 things · 3 statements") and mw.LEGEND in got and "│ a │" in got
    assert "luke · 2 held" in got and "  The port is shared by two a…" in got and "  a very long narrative about…" in got                       # working sets: one line per thing
    assert all("\n" not in x for x in got)
    # too tall for the pane: listed (rows less mind.graph_reserve_rows)
    five = framed(*["│"]*5)
    got = mw.pane_lines(focus="postgres", width=60, rows=10, leaf=lambda p, w: five)   # 10 - title - head/foot - 4 = 3 free
    assert "as a list: it needs 5 rows, 3 free" in got
    assert "as a list: no room to draw (2 rows free)" in mw.pane_lines(focus="postgres", width=60, rows=9, leaf=lambda p, w: five)
    # past mind.graph_max_draw: listed without asking leaf
    real = lucy_config.get
    with mock.patch.object(lucy_config, "get", lambda key, *d: {"nodes": 1, "edges": 10} if key == "mind.graph_max_draw" else real(key, *d)):
        got = mw.pane_lines(focus="postgres", width=60, rows=40, leaf=lambda p, w: pytest.fail("leaf asked"))
    assert any("past mind.graph_max_draw" in x for x in got)
    # the slice is mind.graph_pane_nodes things; things with no statement go on one line
    with mock.patch.object(lucy_config, "get", lambda key, *d: 1 if key == "mind.graph_pane_nodes" else real(key, *d)):
        got = mw.pane_lines(focus="postgres", width=90, rows=40, leaf=lambda p, w: fits)
    assert "· 1 thing · 0 statements" in got[0] and any(x.startswith("no statement: ") for x in got)


def test_mind_pane_reads_from_the_top_and_redraws_on_resize():
    small_mind()
    feed = mw.MindFeed(tmux=lambda *a: "", pane="")
    sizes = []
    with mock.patch.object(mw.MindFeed, "view_lines", lambda self, width, rows: sizes.append((width, rows)) or [f"line {i}" for i in range(30)]):
        feed.load()
        shown = mw.text(feed, 10, 61)
        assert shown[1] == "line 0" and shown[-2] == "line 7"                     # the top first, not the bottom
        feed.key(curses.KEY_DOWN)
        assert mw.text(feed, 10, 61)[1] == "line 1"
        feed.key(curses.KEY_END)
        assert mw.text(feed, 10, 61)[-2] == "line 29"
        feed.key(curses.KEY_HOME)
        assert mw.text(feed, 10, 61)[1] == "line 0"
        feed.pool.shutdown(wait=True)
    assert sizes[0] == (100, 40) and (60, 8) in sizes                              # a new width or height redraws


# ---- beta round 1, B13 (owner: "why is collector activity on the bus or in the mind" -> "its not readable")

def bus_feed(*events):
    feed = mw.BusFeed(tmux=lambda *a: "", pane="")
    mw.run(feed, threading.Event(), events_from(*events))
    return feed


def thoughts_feed(*notes):
    for voice, text in notes:
        lucy_monologue.note(voice, text)
    feed = mw.ThoughtsFeed(tmux=lambda *a: "", pane="")
    feed.load()
    return feed


def body_lines(feed, w=120):
    return [(t, st) for t, st in feed.render(30, w)[1:-1] if t.strip()]


@pytest.mark.parametrize("kind", ["bus", "thoughts"])
def test_chat_and_raw_views(kind):
    """B18: Thoughts and Bus open on the chat (a configured speaker, grouped: a name only when it changes; repeats
    folded into one line with × n), and t toggles the raw form as written (bus: topic and payload; thoughts: _line)."""
    import lucytop.knowledge.monologue as lucy_monologue
    if kind == "bus":
        feed = bus_feed(*[ev(i, "task.finished", {"name": "log_summary", "state": "skipped"}, source="task") for i in (1, 2, 3)],
                        ev(4, "pause.on", {"by": "owner"}, source="control"), ev(5, "pause.off", {"by": "owner"}, source="control"))
        raw_mark, speakers = "task.finished · task ·", ["Tasks", "You"]
    else:
        feed = thoughts_feed(("lucy", "same thought"), ("lucy", "same thought"), ("lucy", "same thought"),
                             ("luke", "a plan"), ("luke", "another plan"))
        raw_mark, speakers = " · lucy · same thought · stream of lucy", ["Lucy", "Luke"]
    import re
    names = set((lucy_config.get("ui.mind_chat.speakers") or {}).values())
    chat = body_lines(feed)
    named = [t.split()[1] for t, _ in chat if re.match(r"\s*\d\d:\d\d \S", t)]     # HH:MM, then the name when it changes
    assert named == speakers and set(named) <= names                                  # one name per run of one speaker
    assert len(chat) == 3 and "× 3" in chat[0][0] and raw_mark not in "\n".join(t for t, _ in chat)
    assert any(p.strip() == speakers[0] and st == mw.speaker_tone(speakers[0]) for p, st in chat[0][1])   # coloured per speaker
    feed.key("T")   # plan 44 T4: T is the detail dial (B32: T, since t terminates a process on Home); Everything is raw
    feed.key("T")
    raw = body_lines(feed)
    assert feed.level == "everything" and len(raw) == 5 and raw_mark in raw[0][0]      # nothing folded, as written
    feed.key("T")
    assert feed.level == "calm" and body_lines(feed) == chat
    assert keys.lookup("mind", "T") == "detail" and keys.check() == []


def test_bus_default_filter_and_errors():
    """The Bus chat (owner: "librarian writes summaries and raw is not really shown"): the librarian's summary line
    speaks as the Collector, a raw collector event never shows in the chat (not even with *), only in the raw view,
    whose key works off the footer; an error state or outcome is red."""
    feed = bus_feed(ev(1, "state.changed.cpu", {"count": 2}),
                    ev(2, "librarian.summary", {"text": "2 listeners opened by postgres and node"}, source="librarian"),
                    ev(3, "llm.call", {"profile": "p", "provider": "x", "outcome": "timeout"}, source="lazy"))
    for star in (False, True):
        if star:
            feed.key("*")
        shown = body_lines(feed)
        assert len(shown) == 2 and any(st == "tone:error" for _, st in shown[-1][1]), shown
        assert shown[0][0].split()[1] == "Collector" and "2 listeners opened by postgres and node" in shown[0][0]
    assert keys.key_for("mind", "raw") is None                                          # raw: the dial's Everything (plan 44 T4)
    feed.set_detail("everything")
    assert any("state.changed.cpu" in t for t, _ in body_lines(feed))                   # debugging only
    feed.set_detail("calm")
    feed.key("\n")                                                                     # Enter: the raw topic and JSON
    assert '"topic": "llm.call"' in "\n".join(mw.text(feed, 40, 120))


def test_mind_pane_first_shows_what_they_think_about():
    small_mind()
    got = mw.sets_lines(width=90)
    assert got[0].startswith("what they think about · lucy 2 · luke 2 · 1 shared")
    text = "\n".join(got)
    assert "Lucy · 1 thing" in text and "Luke · 1 thing" in text and "Shared · 1 thing" in text
    assert "  The database restarts at night" in got and not any("pid 42" in x for x in got)   # ideas, never a thing
    assert text.index("Lucy · 1 thing") < text.index("Luke · 1 thing") < text.index("Shared · 1 thing")
    assert all(mw.cells(x) <= 40 for x in mw.sets_lines(width=40))
    assert "Luke · 1 thing" not in "\n".join(mw.sets_lines(voice="lucy", width=90))   # / voice: that voice and shared
    facts = mw.facts_lines(width=90)
    assert facts[0] == "every machine fact · 1" and any("listens" in x for x in facts[1:])   # collector facts only
    assert not any("slows" in x or "similar" in x for x in facts)
    # the pane: sets first, m the graph, A every machine fact, again (or Esc) back to the sets
    feed = mw.MindFeed(tmux=lambda *a: "", pane="")
    feed.load()
    assert feed.view == "sets" and "working sets" in mw.text(feed, 30, 91)[0]
    for key, view, head in (("m", "graph", "graph · voice active"), ("i", "facts", "machine facts")):   # B32: i, since M is the Monitor on Home
        feed.key(key)
        feed.pool.submit(lambda: None).result()
        assert feed.view == view and head in mw.text(feed, 30, 91)[0]
    feed.key("i")
    assert feed.view == "sets"
    feed.key("m")
    feed.key("\x1b")
    assert feed.view == "sets"
    feed.pool.shutdown(wait=True)
    assert keys.lookup("mind", "*") == "all" and keys.lookup("mind", "i") == "facts" and keys.lookup("mind", "m") == "graph"
    assert keys.lookup("mind", "a") == "approve" and keys.lookup("mind", "A") == "always_allow"   # a/A mean what they mean everywhere
    assert keys.check() == []                                                  # no collision, no override


# ---- beta round 1, B35 (new-user tester: "Esc didn't leave it", "it seemed to freeze the session")

@pytest.mark.parametrize("where, last, want", [
    ("Mind", True, [("last-window", "-t", "%7")]),                                  # back where the owner came from
    ("Mind", False, [("last-window", "-t", "%7"), ("select-window", "-t", mw.HOME)]),   # no last window: Home
    ("Control", True, []),                                                           # Control's leaf: never leaves
])
def test_esc_leaves_the_mind_window(where, last, want):
    calls = []

    def tmux(*a):
        if a[0] == "display-message":
            return where
        calls.append(a)
        if a[0] == "last-window" and not last:
            raise RuntimeError("tmux last-window: no last window")
        return ""
    for kind in ("mind", "thoughts", "bus"):
        calls.clear()
        feed = mw.make(kind, tmux=tmux, pane="%7", **({"draw": False} if kind == "mind" else {}))
        feed.key("\x1b")
        feed.pool.shutdown(wait=True)
        assert calls == want, kind


def test_bus_frames_do_no_work_between_events():
    """The freeze: each frame re-read every event's kind from config (2000 events, ~1.4 s a frame). Now a frame
    re-uses the folded lines until an event or a key changes them."""
    feed = bus_feed(*[ev(i, "llm.call", {"profile": f"p{i}"}, source="lazy") for i in range(1, 200)])
    feed.render(30, 120)
    with mock.patch.object(mw, "kind_of", side_effect=AssertionError("per frame")), \
            mock.patch.object(mw, "readable", side_effect=AssertionError("per frame")):
        for _ in range(3):
            feed.render(30, 120)


# ---- plan 44 T2: the readable mind's layout (one view: the voices' header over Attention, Thinking, Happening) -------

def window(tmux=None):
    """The Mind window's view, loaded from the sandbox's empty data folder, its pools settled."""
    def no_tmux(*a):
        raise RuntimeError("no tmux here")
    win = mw.make(mw.LAYOUT, tmux=tmux or no_tmux, pane="")
    win.load()
    settle(win)
    return win


def settle(win):
    for f in (win, *win.closeables()):
        f.pool.submit(lambda: None).result()


def titles(win):
    """[(row, col, pane)] of the drawn pane titles (their click regions), in the order drawn."""
    return [(r, c0, a.split(":")[1]) for r, c0, c1, a in win.click_map() if a.startswith("pane:") and ":row:" not in a]


@pytest.mark.parametrize("width, mode", [(200, "side"), (140, "stack"), (80, "one")])
def test_pane_order_and_stacking_by_width(width, mode):
    """Left to right Attention, Thinking, Happening; below ui.mind_window.stack_cols they stack, below one_pane_cols
    one shows and Tab moves on (its tabs still name all three, in order); z zooms one and Esc brings all back; no line
    is ever wider than the window."""
    win = window()
    try:
        out = mw.text(win, 40, width)
        assert win.mode == mode and all(mw.cells(x) <= width-1 for x in out)
        got = titles(win)
        assert [p for *_, p in got] == list(mw.PANES)
        rows, cols = [r for r, _, _ in got], [c for _, c, _ in got]
        if mode == "side":
            assert len(set(rows)) == 1 and cols == sorted(cols) and len(set(cols)) == 3
        elif mode == "stack":
            assert set(cols) == {0} and rows == sorted(rows) and len(set(rows)) == 3
        else:
            assert len(set(rows)) == 1 and [r[0] for r in win.rects] == ["attention"]
            for name in (*mw.PANES[1:], mw.PANES[0]):
                win.key("\t")
                mw.text(win, 40, width)
                assert [r[0] for r in win.rects] == [name]
                footer = [a for *_, a in win.click_map() if a.startswith("key:")]
                assert "key:"+keys.key_for("mind", "tell") in footer and "key:F1" in footer   # never cut: dropped by priority
        if mode != "one":
            win.key("z")
            mw.text(win, 40, width)
            assert [r[0] for r in win.rects] == ["attention"]
            win.key("\x1b")
            mw.text(win, 40, width)
            assert [r[0] for r in win.rects] == list(mw.PANES)
            win.key("c")                                   # close Attention: Tab never brings it back, zoomed or not
            win.key("z")
            for _ in range(3):
                win.key("\t")
                mw.text(win, 40, width)
                assert [r[0] for r in win.rects] != ["attention"]
            assert "pane:attention" not in [a for *_, a in win.click_map()]
            win.key("\x1b")
            win.key("\x1b")                                # unzoom, then the closed pane comes back
            win.focus = "attention"
            mw.text(win, 40, width)
            assert [r[0] for r in win.rects] == list(mw.PANES)
            r, c0, _ = titles(win)[1]
            win.key(("mouse", 0, c0, r))                 # a click on a title focuses that pane
            assert win.focus == mw.PANES[1]
        # fw2 in the focused pane: its busy mark in its title, the paging keys, w / ⧉ pops it out
        import lucytop.ui.busy as lucy_busy
        focused = win.pane_feed(win.focus)
        focused.busy = lucy_busy.Busy("reading", clock=iter([0.0]+[5.0]*99).__next__)   # started, 5 s ago
        focused.busy.start()
        out = mw.text(win, 40, width)
        row = next(r for r, _, n in titles(win) if n == win.focus)
        assert focused.busy.text() and focused.busy.text() in out[row]
        focused.busy.stop()
        focused.move = mock.Mock()
        for ch in ("G", "g", curses.KEY_NPAGE, curses.KEY_PPAGE, curses.KEY_HOME, curses.KEY_END):
            win.key(ch)
        assert focused.move.call_count == 6
        with mock.patch("lucytop.ui.popout.open_view", return_value="popped") as pop:
            win.key("w")
            settle(win)
        assert pop.call_args[0][0] == "mind:"+focused.kind
    finally:
        win.close()


@pytest.mark.parametrize("width, state", [(200, "plain"), (140, "help"), (80, "legend"), (80, "zoom"), (60, "off"),
                                          (200, "thinking"), (80, "offline"), (80, "stopped")])
def test_header_is_always_present(width, state):
    """One line per voice on top, Lucy then Luke, in every width and state (F1, the first-open legend, a zoom); a voice
    that isn't running shows that, not a stale line; the presence dot moves on a turn's events, never a timer."""
    import lucytop.knowledge.mind as lucy_mind
    tmux = None
    if state == "thinking":
        db = store.open_db()
        db.execute("INSERT INTO record.episodes(id, source, started) VALUES (?, 'lucy-claude', 1)", ("lucy-claude|C|t1",))
        db.commit()
        db.close()
        tmux = lambda *a: "%1" if a[0] == "show-options" else "0"
    if state == "stopped":   # the pane lives but shows its card (an error, signed out): never "idle"
        tmux = lambda *a: "%1" if a[0] == "show-options" else "01"
    win = window(tmux)
    try:
        win.legend = state == "legend"
        win.help = state == "help"
        win.zoom = state == "zoom"
        if state == "zoom":   # a long line never pushes the presence word off
            win.feeds["attention"].got = {v: {**(win.feeds["attention"].got.get(v) or {}), "header": "word "*60} for v in lucy_mind.VOICES}
            win.presence = {v: "idle" for v in lucy_mind.VOICES}
        if state == "offline":   # any call's outcome can change the offline state: llm.call re-reads it
            with mock.patch.object(mw, "read_offline", return_value=True):
                win.event({"id": 9, "topic": "llm.call", "payload": {"outcome": "unavailable"}})
            assert win.offline and win.top() == len(lucy_mind.VOICES)+1
            win.presence = {v: "idle" for v in lucy_mind.VOICES}   # an idle voice reads offline, as on the status line
        if state == "legend":   # remembered beside Home's own key, neither lost under concurrent writes
            import lucytop.ui.home as home
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(8) as pool:
                list(pool.map(lambda i: mw.ui_state(f"k{i}", i) if i % 2 else home.remember_guide(bool(i % 4)), range(40)))
            mw.ui_state("mind_legend_seen", True)
            assert all(mw.ui_state(f"k{i}") == i for i in range(1, 40, 2)) and mw.ui_state("guide_hidden") is not None
        if state == "off":
            win.feeds["attention"].got = {v: {**(win.feeds["attention"].got.get(v) or {}), "header": "STALE"} for v in lucy_mind.VOICES}
            win.presence = {v: "off" for v in lucy_mind.VOICES}
        if state == "thinking":
            win.event({"id": 9, "topic": "journal.lucy-claude", "payload": {"id": 3, "kind": "request", "episode": "lucy-claude|C|t1"}})
            settle(win)
            assert win.presence["lucy"] == "thinking" and win.presence["luke"] == "idle" and win.pulse["lucy"]
        out = mw.text(win, 30, width)
        heads = [(r, a) for r, c0, c1, a in win.click_map() if a.startswith("voice:")]
        assert heads == [(i, "voice:"+v) for i, v in enumerate(lucy_mind.VOICES)]
        assert all(out[i].strip() for i in range(len(lucy_mind.VOICES)))
        if state == "stopped":
            assert all(win.presence[v] == "stopped" and out[i].rstrip().endswith("stopped") for i, v in enumerate(lucy_mind.VOICES))
        if state == "off":
            assert not any("STALE" in x for x in out)
        for i, v in enumerate(lucy_mind.VOICES):   # the presence word always shows whole
            word = mw.presence_word(win.presence[v], win.offline)
            assert word != "idle" or not win.offline
            assert not word or out[i].rstrip().endswith(" · "+word)
        if state == "thinking":
            look = mw.setting("presence")["thinking"]
            assert out[0].startswith(look["pulse"]) and look["word"] in out[0]
        assert all(mw.cells(x) <= width-1 for x in out)
    finally:
        win.close()


@pytest.mark.parametrize("pane", mw.PANES)
def test_empty_states(pane):
    """An empty mind (no store, no thoughts, no events): each pane says what will appear there, never a blank, and the
    Attention card keeps its sections (focus, In mind 0 of 0, Brought back), each with its empty line."""
    from lucytop.core.text import flow
    win = window()
    try:
        win.legend = False
        while win.focus != pane:
            win.key("\t")
        out = mw.text(win, 30, 80)
        name, y, x, rows, cols = win.rects[0]
        body = [line[x:x+cols].rstrip() for line in out[y+1:y+rows]]
        assert name == pane and any(body) and not any("unavailable" in b for b in body)
        empty = mw.setting("empty")
        if pane == "attention":
            want = [mw._say(empty[k], **mw._voice_words(win.voice)) for k in ("in_mind", "brought_back")]
            assert all(flow(t, cols, lead="  ")[0] in body for t in want)
        else:
            assert body[0] == flow(empty[pane], cols)[0]
    finally:
        win.close()


# ---- plan 44 T3: THINKING (the streams as a dialogue) and HAPPENING (what was done, raw hidden) ---------------------

WORDS = " ".join(f"w{i}" for i in range(60))   # a long thought: wraps, then … more (Enter)


def pane_body(win, pane, width=80, h=40):
    """The pane's body lines as drawn, and its row regions, with that pane focused (one pane at 80 columns)."""
    win.legend = False
    while win.focus != pane:
        win.key("\t")
    out = mw.text(win, h, width)
    name, y, x, rows, cols = win.rects[0]
    lines = [line[x:x+cols].rstrip() for line in out[y+1:y+rows]]
    while lines and not lines[-1]:
        lines.pop()
    return lines, [(r, a) for r, _, _, a in win.click_map() if a.startswith(f"pane:{pane}:row:")]


@pytest.mark.parametrize("case", ["lucy", "luke", "librarian", "you", "focus_move", "fold"])
def test_thinking_dialogue_layout_and_fold(case):
    """Thinking: Lucy flush left, Luke ui.mind_window.luke_indent in, the librarian a third speaker in its own tone
    (ui.palette: dim italic), your steering and focus moves as lines (the diary voice, from narratives; plumbing like a
    pid left out), repeats folded with × n since HH:MM; a thought wraps under itself to item_lines, every line is a
    selectable row and Enter opens it whole."""
    import time
    import lucytop.knowledge.attention as lucy_attention
    from lucytop.core.text import palette_roles, repeat_note
    t = time.time()
    said, name = WORDS, {"luke": "Luke", "librarian": "Librarian", "you": "You"}.get(case, "Lucy")
    if case in ("lucy", "luke"):
        lucy_monologue.note(case, WORDS)
    elif case == "librarian":
        lucy_monologue.note("librarian", WORDS, writer="librarian")
    elif case == "you":
        said = lucy_attention.steer("lucy", "focus", "disk")["text"]
    elif case == "focus_move":
        with store.connect() as db:
            store.publish(db, "mind.working_set", "lucy", {"voice": "lucy", "entered": ["disk"], "left": ["claude (pid 42)"]})
        said = lucy_thoughts._diary("working_set", None, entered="disk")
    else:
        said = "same thought"
        for i in range(3):
            lucy_monologue.note("lucy", said, now=t-300+60*i)
    win = window()
    try:
        lines, rows = pane_body(win, "thinking")
        feed = win.pane_feed("thinking")
        indent = int(mw.setting("luke_indent")) if name == "Luke" else 0
        hang = indent+len("HH:MM ")+int(mw.setting("name_width"))+1
        assert lines[0][indent:indent+5].replace(":", "").isdigit() and lines[0][indent+6:].split()[0] == name
        assert all(not l[:hang].strip() and l[hang] != " " for l in lines[1:])       # wrapped under the sentence, never split
        assert all(mw.cells(l) <= 79 for l in lines) and "pid 42" not in "\n".join(lines)
        pieces = feed.lines(feed.width)[0][1]
        assert (name.ljust(int(mw.setting("name_width")))+" ", mw.speaker_tone(name)) in pieces   # each speaker's colour
        if case == "librarian":
            assert "italic" in palette_roles()["librarian"][3] and pieces[-1][1] == mw.speaker_tone(name)
        if said == WORDS:
            assert len(lines) == int(mw.setting("item_lines")) and lines[-1].endswith(lucy_config.get("ui.text.more"))
        else:
            assert " ".join(" ".join(l.split()) for l in lines).count(said) == 1
        if case == "fold":
            assert len(lines) == 1 and repeat_note(3, mw._hhmm(t-300)) in lines[0]
        assert [r for r, _ in rows] == [rows[0][0]+i for i in range(len(lines))]          # every line selectable
        r, action = rows[-1]
        win.key(("mouse", 0, 3, r))
        picked = feed.lines(feed.width)[0][1]                                               # selected: reversed, its tone kept
        assert all(st.startswith("sel:") for p, st in picked if p.strip()) and ("sel:"+mw.speaker_tone(name)) in [st for _, st in picked]
        win.key(("mouse", 0, 3, r))                                                        # a double click: the card
        card = " ".join(" ".join(pane_body(win, "thinking")[0]).split())
        assert feed.detail is not None and said in card
        win.key("\x1b")
        assert feed.detail is None and feed.sel is not None
    finally:
        win.close()


@pytest.mark.parametrize("topic, source, payload, shown", [
    ("state.changed.cpu", "collector", {"count": 2}, None),                     # the collector's raw readings
    ("journal.lucy-claude", "lucy-claude", {"kind": "request"}, None),
    ("stream.lucy", "lucy", {"text": "a stream line"}, None),                   # Thinking's, never Happening's
    ("mind.working_set", "lucy", {"voice": "lucy", "entered": ["disk"]}, None),
    ("librarian.summary", "librarian", {"text": "2 listeners opened by postgres and node"}, ("Collector", None)),
    ("plan.handoff", "luke", {"plan": "cleanup", "step": 1, "what": "a dry run"}, ("Luke", "act")),
    ("action.proposed", "librarian", {"id": 1, "kind": "model", "state": "proposed", "title": "Initialize"}, ("Librarian", "waiting")),
    ("pause.on", "control", {"by": "owner"}, ("You", None)),
    ("llm.call", "task", {"profile": "mind_reflect", "provider": "claude", "outcome": "ok"}, ("Tasks", None)),   # B54: a task's call
])
def test_happening_filters_raw(topic, source, payload, shown):
    """Happening shows the librarian's Collector lines, Lucy's and Luke's acts (▸), what waits on you (⚖) and You;
    raw collector events, the streams and focus moves never show in it, not even with *, only in the raw view (a
    debugging key off the footer). Every line is selectable and Enter shows it whole, then its topic and JSON."""
    feed = bus_feed(ev(1, topic, payload, source=source))
    for star in (False, True):
        if star:
            feed.key("*")
        chat = body_lines(feed, 80)
        if shown is None:
            assert not chat or all(topic not in t and "a stream line" not in t for t, _ in chat), chat
            continue
        name, mark = shown
        line = chat[0][0]
        assert line.split()[1] == name and len(chat) == len(feed.owners) == feed.selectable()
        assert not any(f"#{payload.get('id')}" in t for t, _ in chat)                    # ids only on Enter
        marks = mw.setting("marks")
        assert (marks[mark] in line.split()[2:3]) if mark else not any(m in line for m in marks.values())
    feed.set_detail("everything")                                                      # raw: the dial's Everything only
    assert any(topic in t for t, _ in body_lines(feed, 80))
    feed.set_detail("calm")
    if shown is not None:
        feed.key("\n")
        card = "\n".join(mw.text(feed, 40, 80))
        said = feed.groups()[-1]["e"]["said"]
        assert feed.detail is not None and f"{topic} · " in card and said.split()[0] in card
        opened = feed.sel
        feed.event(ev(2, topic, payload, source=source))                                 # a repeat: the card stays open
        assert feed.sel == opened and feed.detail == opened and "× 2" in "\n".join(mw.text(feed, 40, 80))
        import lucytop.knowledge.mind.thoughts as lucy_thoughts
        other = "luke" if source != "luke" else "lucy"                                   # the same sentence by another speaker
        two = bus_feed(ev(1, topic, payload, source=source), ev(2, topic, payload, source=other))
        speakers = {lucy_thoughts.speaker(mw.chat_source(mw.readable(ev(1, topic, payload, source=s))))[0] for s in (source, other)}
        assert len(two.groups()) == len(speakers)


def thought(i):
    who = ("lucy", "luke", "librarian")[i % 3]
    return {"at": 1_700_000_000+i, "who": who, "what": f"thought {i}", "where": f"stream of {who}",
            "said": f"thought number {i} about the disk and the fan, which wraps in a narrow pane", "line": f"raw {i}"}


@pytest.mark.parametrize("measure", ["work", pytest.param("clock", marks=[pytest.mark.slow, pytest.mark.serial])])
def test_draw_is_bounded_with_2000_lines(measure):
    """2,000 thoughts and 2,000 events: a frame redraws from what was worked out (no folding, flowing or narrating on
    the draw path), a new event flows only its own line, and (clock) frames stay fast."""
    import time
    import lucytop.core.text as text
    win = window()
    try:
        win.legend = False
        thinking, happening = win.feeds["thinking"], win.feeds["happening"]
        happening.all = True
        thinking.items.extend(thought(i) for i in range(2000))
        for i in range(2000):
            happening.event(ev(10+i, "task.finished", {"name": f"job{i}", "state": "done"}, source="task"))
        assert len(thinking.items) == len(happening.items) == 2000
        start = time.perf_counter()
        mw.text(win, 50, 200)
        first = time.perf_counter()-start
        if measure == "work":
            with mock.patch.object(mw, "chat_entry", side_effect=AssertionError("per frame")), \
                    mock.patch.object(mw, "readable", side_effect=AssertionError("per frame")), \
                    mock.patch.object(text, "fold_repeats", side_effect=AssertionError("per frame")):
                for _ in range(3):
                    mw.text(win, 50, 200)
            happening.event(ev(5000, "task.finished", {"name": "new", "state": "done"}, source="task"))
            with mock.patch.object(mw, "chat_entry", wraps=mw.chat_entry) as made:
                mw.text(win, 50, 200)
            assert made.call_count <= 2   # the new line, and the new oldest one (its name now shows: the oldest left)
        else:
            frames = []
            for i in range(20):
                start = time.perf_counter()
                mw.text(win, 50, 200)
                frames.append(time.perf_counter()-start)
            happening.event(ev(5000, "task.finished", {"name": "new", "state": "done"}, source="task"))
            start = time.perf_counter()
            mw.text(win, 50, 200)
            change = time.perf_counter()-start
            assert max(frames) < 0.05 and change < 0.25 and first < 2.0, (max(frames), change, first)
    finally:
        win.close()


# ---- plan 44 T4: interactions (steering, talk-back, Tab, V, the dial, /) -------------------------------------------

def steer_window():
    """The view with a known Attention card for both voices (a thing in mind, an idea) and a real idea in the mind
    whose hypothesis an owner's verdict confirms or contradicts; one Thinking line."""
    state = store.open_db()
    m = lucy_mind.Mind(state=state)
    m.node("entity:svc:1", "entity", "svc1")
    made = guess(state, "The first service may be slow", about="entity:svc:1")
    m.inject("lucy", [made])
    m.close()
    state.close()
    lucy_monologue.note("lucy", "the disk is filling up")
    db = store.open_db()   # a focus move: a Thinking line that names a node in the mind (svc1)
    store.publish(db, "mind.working_set", "lucy", {"voice": "lucy", "entered": ["svc1"], "left": []})
    db.commit()
    db.close()
    win = window()
    win.legend = False
    card = {"focus": [{"kind": "empty", "text": "nothing"}], "in_mind": [{"id": "entity:svc:1", "kind": "thing", "label": "svc1",
                                                                         "text": "svc1 is running"},
                                                                        {"id": "plain", "kind": "fact", "label": "plain", "text": "a plain thing"}],
            "ideas": [{"id": made, "text": "The first service may be slow", "about": "entity:svc:1", "supports": 0, "contradicts": 0}], "total": 1}
    win.feeds["attention"].got = {v: dict(card) for v in lucy_mind.VOICES}
    win.feeds["attention"].bump()
    win.made = made
    return win


@pytest.mark.parametrize("key, verb, pane, sel", [("f", "focus", "attention", ("in_mind", 0)), ("+", "keep", "attention", ("in_mind", 0)),
                                                  pytest.param("-", "let_go", "thinking", "thinking about svc1", id="--let_go-thinking-0"),
                                                  ("C", "confirm", "attention", ("ideas", 0)),
                                                  ("W", "wrong", "attention", ("ideas", 0)), ("S", "ignore", "attention", ("in_mind", 0)),
                                                  ("C", None, "attention", ("in_mind", 0)), ("f", None, "thinking", None),
                                                  (">", "tell", "attention", None), ("?", "tell", "attention", ("in_mind", 0)),
                                                  pytest.param("+", None, "thinking", "disk", id="+-None-thinking-no-node"),
                                                  pytest.param("S", None, "attention", ("in_mind", 1), id="S-None-attention-no-kind")])
def test_steering_keys_reach_steer_as_the_owner(key, verb, pane, sel):
    """The steering keys act on the focused pane's selected line through knowledge/attention.steer, by the owner (no
    other writer), on the pool: f focus, + keep, - let go, C / W an idea's verdict (a revision in the owner's
    name: as sure as the owner's word, or no longer true and out of mind), S the thing's kind into mind.attenuate; a
    key that doesn't fit the selection (or no selection, a Thinking line naming no node in mind, a thing with no kind of
    its own) says why and writes nothing; a Thinking line steers by the node it names. The verdict leaves the idea's
    activation and creation as they were. The talk-back line (> or ?) says it to the voices (plane/chat.say, door mind;
    plan 44 T4b), the window staying where it is."""
    import lucytop.knowledge.attention as lucy_attention
    import lucytop.plane.chat as lucy_chat
    win = steer_window()
    try:
        while win.focus != pane:
            win.key("\t")
        mw.text(win, 40, 200)
        feed = win.pane_feed(pane)
        if sel is not None:
            feed.sel = sel if pane == "attention" else next(k for k in feed.entry_keys() if sel in k[1])
        def idea_state():
            mdb = lucy_mind.read_only()
            try:
                return (mdb.execute("SELECT created FROM nodes WHERE id=?", (win.made,)).fetchone(),
                        mdb.execute("SELECT voice, a, t FROM activation WHERE node=?", (win.made,)).fetchall())
            finally:
                mdb.close()
        before = idea_state()
        assert keys.lookup("mind", key) == ("ask" if key == "?" else verb or keys.lookup("mind", key))
        with mock.patch.object(lucy_attention, "steer", wraps=lucy_attention.steer) as steer, \
                mock.patch.object(lucy_chat, "say", return_value={"to": ["lucy", "luke"]}) as ask, \
                mock.patch.object(lucy_chat, "try_now", return_value={}):
            win.key(key)
            if verb == "tell":
                out = mw.text(win, 40, 200)
                row = next(r for r, _, _, a in win.click_map() if a == "tell")
                assert out[row].startswith(win.tell.prompt()) and win.input is not None
                if key == "?":
                    assert win.tell.text == mw._say(mw.setting("tell")["about"], item="svc1")
                for ch in "f+hi":
                    win.key(ch)
                assert win.tell.text.endswith("f+hi")   # the line takes every key, a steering key too
                win.key("\n")
            settle(win)
        if verb == "tell":
            about = mw._say(mw.setting("tell")["about"], item="svc1") if key == "?" else ""
            assert ask.call_args.args == (about+"f+hi", "mind")
            assert win.tell.text is None and not steer.called
            return
        if verb is None:   # nothing fits: said on the pane's title, nothing written
            assert not steer.called and feed.message[1] and feed.message[0] in mw.setting("steer").values()
            return
        assert steer.called, (feed.message, win.selection())
        (voice, called, arg), kw = steer.call_args
        assert (voice, called) == ("lucy", verb) and "by" not in kw and not feed.message[1], feed.message   # the default: the owner
        assert pane != "thinking" or arg == "svc1"                                     # the node the line names, by its label
        db = store.open_db()
        try:
            topic, source, payload = db.execute("SELECT topic, source, payload FROM events ORDER BY id DESC LIMIT 1").fetchone()
            line = db.execute("SELECT source, text FROM journal WHERE source='user' ORDER BY id DESC LIMIT 1").fetchone()
        finally:
            db.close()
        assert (topic, source, json.loads(payload)["verb"]) == ("mind.steer", "owner", verb) and line[1] == feed.message[0]
        if verb in ("confirm", "wrong"):
            mdb = lucy_mind.read_only()
            try:
                state, sure, valid_to, meta = mdb.execute("SELECT state, confidence, valid_to, meta FROM graph.ideas WHERE id=?", (win.made[7:],)).fetchone()
            finally:
                mdb.close()
            want = "confirmed" if verb == "confirm" else "contradicted"
            assert json.loads(meta)["status"] == want and (valid_to is None, state) == ((True, "live") if verb == "confirm" else (False, "dormant"))
            assert sure == (lucy_config.get("memory.confidence_prior")["owner"] if verb == "confirm" else 0)
            assert idea_state() == before and before[1]                                 # activation and created untouched
        if verb == "ignore":
            assert arg == "entity:svc:*" and arg in lucy_config.get("mind.attenuate.lucy")
    finally:
        win.close()


@pytest.mark.parametrize("verb", list(mw.STEERS)+["tell"])
def test_a_voice_never_steers(verb, monkeypatch):
    """Steering and talking back are the owner's: each verb is in VOICE_REFUSED (security.json, add-only), so MCP
    dashboard_key never sends its key in any view (nor reaches the Mind window, read-only through read_pane), and
    steer itself refuses a voice's writer or a voice's pane."""
    import lucytop.knowledge.attention as lucy_attention
    from tests.lucy.test_lucy_mcp import guard_tmux
    key = keys.key_for("mind", verb)
    assert verb in keys.VOICE_REFUSED and key in keys.voice_refused_keys() and keys.check() == []
    calls = []
    with mock.patch("lucytop.lucy.mcp.tmux", side_effect=guard_tmux(calls=calls)), mock.patch("time.sleep"):
        for view in ("console", "Home", "window"):
            assert lucy_mcp.dashboard_key(view, key).startswith("Error"), view
            assert lucy_mcp.dashboard_click(view, "x").startswith("Error") or view != "window"
    assert not [a for a in calls if a[0] == "send-keys"]
    if verb in mw.STEERS:
        with pytest.raises(lucy_attention.Refused):
            lucy_attention.steer("lucy", verb, "svc1", by="lucy")
        monkeypatch.setenv("LUCY_PANE", "C")
        with pytest.raises(lucy_attention.Refused):
            lucy_attention.steer("lucy", verb, "svc1")


@pytest.mark.parametrize("width", [200, 80])
def test_tab_and_voice_cycling(width):
    """Tab moves to the next pane and wraps; V switches the voice (Attention, its title, the talk-back line), and a
    click on a header voice does too; T turns the detail dial Calm → Normal → Everything → Calm in every pane and is
    remembered; / filters text in every pane. No line is wider than the window, at 200 and 80 columns."""
    win = steer_window()
    try:
        seen = []
        for _ in range(len(mw.PANES)+1):
            seen.append(win.focus)
            win.key("\t")
        assert seen == [*mw.PANES, mw.PANES[0]]
        V = keys.key_for("mind", "voice")
        for want in ("luke", "lucy"):
            win.key(V)
            out = mw.text(win, 40, width)
            assert win.voice == want == win.tell.target and win.tell.prompt() in "\n".join(out)
            assert any(st == "tone:"+want and want.capitalize() in p for row in win.render(40, width)[:2] for p, st in row[1])
        win.key(("mouse", 0, 2, 1))   # a click on Luke's header line
        assert win.voice == "luke"
        T = keys.key_for("mind", "detail")
        for want in (*mw.LEVELS[1:], mw.LEVELS[0]):
            win.key(T)
            settle(win)
            assert win.level == want and all(f.level == want for f in win.feeds.values())
            assert win.feeds["happening"].all == (want != "calm") and win.feeds["thinking"].internals == (want == "everything")
            assert mw.ui_state("mind_detail") == want
        win.key(T)
        settle(win)
        again = window()
        assert again.level == mw.LEVELS[1]
        again.close()
        made, real = [], mw.make   # MCP read_pane("window") never follows the owner's dial: always detail_default
        with mock.patch.object(mw, "make", lambda kind, **kw: made.append(real(kind, **kw)) or made[-1]):
            mw.offscreen(mw.LAYOUT)
        assert made[0].level == mw.default_level() != mw.LEVELS[1]
        for pane, word, gone in (("attention", "slow", "svc1 is running"), ("thinking", "disk", None)):
            while win.focus != pane:
                win.key("\t")
            win.key("/")
            for ch in word+"\n":
                win.key(ch)
            body = "\n".join(mw.text(win, 40, width))
            assert word in body and (gone is None or gone not in body)
        out = mw.text(win, 40, width)
        assert all(mw.cells(x) <= width-1 for x in out) and any(a == "tell" for *_, a in win.click_map())
    finally:
        win.close()


# ---- plan 44 T4b: the group chat's line ("Say to everyone ›") ------------------------------------------------------

@pytest.mark.parametrize("case", ["approve", "x", "cancel", "voice_text", "say"])
def test_say_line_decides_only_through_the_card(case):
    """The line parses approve / reject / a / x #N locally: the console's ⚠ card (id, kind, title, risk, h: tag) shows
    first and only y decides, by owner-chat; the same words from a voice's reply decide nothing; any other line is the
    owner's (plane/chat.say, door mind) and the window stays."""
    import lucytop.plane.actions as lucy_actions
    import lucytop.plane.chat as lucy_chat
    import lucytop.ui.console as lucy_console
    with store.connect() as db:
        n = lucy_actions.propose(db, "tool", "read hosts", "spends", "task:r1", {"tool": "read_file", "args": {}, "why": "w", "run": "r1"})
        h = lucy_actions.get(db, n).args_hash[:8]
    def state():
        with store.connect() as db:
            a = lucy_actions.get(db, n)
            return a.state, a.decided_by
    if case == "voice_text":   # Lucy's reply says it: a line in the stream, never a decision
        with store.connect() as db:
            with db:
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (lucy_chat.THREAD, json.dumps(
                    {"id": 1, "to": ["lucy", "luke"], "state": "open", "lines": {}, "plans": {}, "authors": {}})))
                lucy_chat.heard(db, "C", f"approve #{n}")
        assert state() == ("proposed", None)
        return
    win = window()
    win.legend = False
    try:
        with mock.patch.object(lucy_chat, "say", wraps=lucy_chat.say) as say, mock.patch.object(lucy_chat, "try_now", return_value={}):
            win.key(">")
            for ch in {"approve": f"approve #{n}", "x": f"x #{n}", "cancel": f"a #{n}", "say": "tidy the logs"}[case]+"\n":
                win.key(ch)
            settle(win)
        if case == "say":
            assert say.call_args.args == ("tidy the logs", "mind") and win.confirm is None and win.tell.text is None
            assert state() == ("proposed", None)
            return
        assert not say.called and win.confirm is not None
        foot = mw.text(win, 40, 200)[-1]
        assert foot.startswith(lucy_console.MARK) and f"#{n}" in foot and f"h:{h}" in foot and "spends" in foot
        assert state() == ("proposed", None)          # nothing decided before y
        win.key("n" if case == "cancel" else "y")
        settle(win)
        assert win.confirm is None
        assert state() == {"approve": ("approved", "owner-chat"), "x": ("rejected", "owner-chat"), "cancel": ("proposed", None)}[case]
    finally:
        win.close()


def test_legend_lists_every_glyph_used():
    """Plan 44 T6: every mark the Mind window draws for a thing (mind.attention.glyphs), a trend and the graph's focus is
    named in the legend (ui.mind_window.legend), so no glyph goes unexplained when the config adds one."""
    legend = {item.split()[0] for line in lucy_config.get("ui.mind_window.legend") for item in line.split(" · ") if item.split()}   # each named mark leads its item
    used = {*lucy_config.get("mind.attention.glyphs").values(), *lucy_config.get("mind.attention.trends").values(),
            lucy_config.get("ui.mind_window.graph.center")}
    assert {g for g in used if g not in legend} == set()


@pytest.mark.real_tools("git")
def test_scenario_12_forget_through_the_chat_door(tmp_path, settings):
    """Doc 51 ruling (a), 51c scenario 12: the owner's `forget <what>` on the Mind line finds the items (no voice, no
    model), shows the ⚠ card naming them, and only y erases. Afterwards (I-forget) nothing of it remains: memories and
    the summary citing them, library chunks and the vectors snapshot, journal, events, streams, mind, the Stacks page's
    lines and every git version of them; tombstones say who forgot what and when, with no content."""
    import re
    import subprocess
    import numpy as np
    import lucytop.knowledge.engine as lucy_engine
    import lucytop.knowledge.library as lucy_library
    import lucytop.knowledge.lineage as lucy_lineage
    import lucytop.knowledge.memory as lucy_memory
    import lucytop.knowledge.recall as lucy_recall
    import lucytop.knowledge.spaces as lucy_spaces
    import lucytop.knowledge.stacks as lucy_stacks
    import lucytop.knowledge.stacktidy as lucy_stacktidy
    import lucytop.plane.journal as lucy_journal
    secret, kept = "my sister Ana moved to Porto last spring", "the owner prefers tea in the morning"
    settings(**{"stacks.folder": str(tmp_path/"stacks")})
    page = lucy_stacks.page_path("people", "ana")
    lucy_stacks.write(page, f"{kept}\n\n{secret}\n", {}, author="owner", why="seed")
    lucy_stacks.write(page, f"{kept}\n\n{secret}\nshe visits in June\n", {}, author="owner", why="more")
    mid = lucy_memory.remember(secret, source="owner")
    other = lucy_memory.remember(kept, source="owner")
    gist = lucy_memory.remember("Ana lives abroad", source="auto")
    calls = lucy_memory.remember("call Ana on Sundays", source="owner")   # cites the page, not the passage: kept
    with store.connect() as db:
        set_memory(db, calls, sources=["owner", "stack:people/ana.md"])
        with db:
            paged = lucy_memory.auto_write(db, "Ana: family notes", "small", sources=["stack:people/ana.md"])
            lucy_memory._set_meta(db, lucy_stacktidy.GISTS, {"people/ana.md": {"sha": "x", "memory": paged}})
            lucy_lineage.record(db, "memory:"+gist, ["memory:"+mid])   # a summary citing it
            lucy_journal.record_now(db, "lucy-claude", "reply", f"noted: {secret}")
            store.publish(db, "stream.lucy", "lucy", {"text": f"I heard {secret}"}, commit=False)
        lucy_monologue.note("lucy", f"remember that {secret}", db=db)
    kdb = lucy_library.connect()
    engine = lucy_engine.NumpyEngine("test", 4)
    for doc, text, kind, ref in ((f"memory:{mid}", secret, "memory", f"memory:{mid}"), ("stack:people/ana.md", secret, "stack", "people/ana.md"),
                                 (f"memory:{other}", kept, "memory", f"memory:{other}")):
        lucy_library.upsert_doc(kdb, {"id": doc, "ref": ref, "kind": kind, "source": "memories" if kind == "memory" else "stacks"}, [text])
        (cid, h), = kdb.execute("SELECT id, hash FROM chunks WHERE doc=?", (doc,)).fetchall()
        ids = [lucy_recall.engine_id(cid, h)]+([doc] if kind == "memory" else [])   # a page's rows are its chunks
        engine.add(ids, np.ones((len(ids), 4), dtype=np.float32), [{"kind": kind}]*len(ids))
    kdb.close()
    snap = lucy_spaces.snapshot("fast")
    snap.parent.mkdir(parents=True, exist_ok=True)
    engine.save(snap)
    win = window()
    win.legend = False
    try:
        win.key(">")
        for ch in "forget Ana moved to Porto\n":
            win.key(ch)
        settle(win)
        settle(win)
        assert win.confirm is not None and any("people/ana.md" in x and "Porto" in x for x in win.erase_list)
        assert any(x.startswith("summary") or "Ana lives abroad" in x for x in win.erase_list)   # what cites it, listed
        assert "summary of people/ana.md (will be rewritten without it): Ana: family notes" in win.erase_list
        assert "cites this page, kept: call Ana on Sundays" in win.erase_list
        assert win.erase_list[0].startswith("you said: ") and win.erase_list[1].startswith("In all: ")   # their words, the count, the rest
        assert not any("idea:" in x or re.search(r"\bm:[0-9a-f]{6,}", x) for x in win.erase_list)
        with store.connect() as db:
            assert lucy_memory.get(db, mid) is not None   # nothing erased before y
        win.key("y")
        settle(win)
        settle(win)
        assert any("erased everywhere: " in x for x in mw.text(win, 24, 80))   # the result, over the panes until a key
        win.key("j")
        assert not win.told
    finally:
        win.close()
    with store.connect() as db:
        assert lucy_memory.get(db, mid) is None and lucy_memory.get(db, gist) is None and lucy_memory.get(db, other)
        assert lucy_memory.get(db, paged) is None and lucy_memory.get(db, calls)
        assert "people/ana.md" not in lucy_stacktidy._meta(db, lucy_stacktidy.GISTS, {})   # queued for a fresh gist
        rows = [" ".join(map(str, r)) for (t,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
                for r in db.execute(f'SELECT * FROM "{t}"')]
        assert any("forgotten #" in r for r in rows)
    stores = rows+[" ".join(map(str, r)) for path in (lucy_library.path(), lucy_mind.path()) if path.exists()
                   for db in [__import__("sqlite3").connect(path)]
                   for (t,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
                   for r in db.execute(f'SELECT * FROM "{t}"')]
    root = tmp_path/"stacks"
    git = subprocess.run(["git", "-C", str(root), "cat-file", "--batch-all-objects", "--batch"], capture_output=True).stdout
    files = [p.read_text(errors="replace") for p in root.rglob("*") if p.is_file() and ".git" not in p.parts]
    for needle in ("Ana moved to Porto", mid, "Ana lives abroad"):
        assert not [r for r in stores if needle in re.sub(r'forgotten #\S+|"forgotten": "[^"]*"', "", r)], needle
        assert needle.encode() not in git and not [f for f in files if needle in f], needle
    with np.load(snap) as s:
        assert not [i for i in s["ids"] if mid in str(i) or "people/ana" in str(i)] and len(s["ids"]) == 2
    assert kept in lucy_stacks.read(page).body and "she visits in June" in lucy_stacks.read(page).body


@pytest.mark.parametrize("topic, kind, who", [("action.finished", "draft", "You"), ("action.started", "model", "Tasks"),
                                              ("action.proposed", "draft", "Luke")])
def test_an_approved_act_never_speaks_as_its_proposer(topic, kind, who):
    import lucytop.knowledge.mind.thoughts as lucy_thoughts
    import lucytop.plane.journal as lucy_journal
    assert lucy_thoughts.speaker(mw.chat_source(ev(1, topic, {"kind": kind}, "luke")))[0] == who
    row = {"at": 0, "source": "lucy-claude", "kind": "approval", "episode": "e", "refs": None}
    shown = lucy_journal.format_timeline([{**row, "text": f"{topic.split('.')[1]} {kind} #4: x"}], 0)[1]
    assert {"You": " user ", "Tasks": " task ", "Luke": " lucy-claude "}[who] in shown
