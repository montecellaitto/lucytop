"""The one key grammar (design 28 §3, plan 36 Task 1): the table in config (ui.keys), its collision check, the key guard
(in code: a config edit never rebinds the ⚠ y/n answer nor lets a destructive key skip its confirmation) and F1 help."""
from concurrent.futures import Future

import curses

import pytest
import yaml

import lucytop.core.config as lucy_config
import lucytop.core.keys as keys
import lucytop.lucy.settings as lucy_settings
import lucytop.ui.help as lucy_help

SCOPES = ("common", "home", "control", "mind", "fkeys")


@pytest.fixture(autouse=True)
def fresh():
    lucy_config.reset()
    yield
    lucy_config.reset()


def override(**scopes):
    """Write ui.keys.<scope> overrides straight into settings.yaml (as a hand edit would), bypassing Settings' checks."""
    path = lucy_config.overrides_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump({"lucytop.yaml": {"ui": {"keys": scopes}}}))
    lucy_config.reset()


def raw_table(monkeypatch, **scopes):
    """ui.keys as config would hand it over, with no schema in the way (a hand-edited repo file)."""
    real = lucy_config.get
    shipped = real("ui.keys")
    raw = {s: scopes.get(s, shipped[s]) for s in SCOPES}
    monkeypatch.setattr(lucy_config, "get", lambda path: raw if path == "ui.keys" else real(path))


class _NoDuplicates(yaml.SafeLoader):
    pass


def _mapping(loader, node, deep=False):
    seen = set()
    for key_node, _ in node.value:
        key = loader.construct_object(key_node, deep=deep)
        assert key not in seen, f"duplicate key {key!r} in config/lucytop.yaml line {key_node.start_mark.line+1}"
        seen.add(key)
    return yaml.SafeLoader.construct_mapping(loader, node, deep)


_NoDuplicates.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _mapping)


def test_keys_no_collision_per_scope():
    # the shipped file: no key written twice in one scope (YAML would keep the last silently)
    shipped = yaml.load((lucy_config.ROOT/"config/lucytop.yaml").read_text(encoding="utf-8"), Loader=_NoDuplicates)["ui"]["keys"]
    assert set(shipped) == set(SCOPES)
    assert keys.check() == []
    table = keys.table()
    assert set(table) == set(SCOPES)
    for scope in SCOPES:   # every scope, and each view scope together with the common keys it falls through to
        assert all(isinstance(k, str) and isinstance(v, str) for k, v in table[scope].items()), scope
        if scope in ("home", "control"):
            both = set(table[scope]) & set(table["common"])
            assert not [k for k in both if table[scope][k] != table["common"][k]], scope
    # a collision is reported, scope by scope
    override(home={"p": "pin", "e": "pin"}, control={"1": "section", "d": "versions"})
    problems = keys.check()
    assert any("home" in p and "'e'" in p for p in problems), problems
    assert any("control" in p and "'d'" in p for p in problems), problems
    assert keys.lookup("home", "e") == "pin" and keys.lookup("control", "e") == "edit"


def test_check_reports_a_pause_key_colliding_with_an_fkey(monkeypatch):
    real = lucy_config.get
    monkeypatch.setattr(lucy_config, "get", lambda path: "F9" if path == "ui.pause_key" else real(path))
    assert any("pause_key" in p and "F9" in p for p in keys.check())


def test_always_allow_is_A_not_a():
    for scope in ("common", "control"):
        assert keys.lookup(scope, "A") == "always_allow"
        assert keys.lookup(scope, "a") == "approve"
    assert {"approve", "always_allow"} <= keys.DESTRUCTIVE


def test_grammar_meanings():
    want = {"Enter": "open", "Esc": "back", "q": "quit", "e": "edit", "=": "set", "o": "toggle", "!": "run", "s": "stop",
            "a": "approve", "x": "reject", "d": "diff", "v": "versions", "u": "undo", "/": "find", "?": "ask",
            "Space": "hold", "w": "window", "g": "top", "G": "bottom"}   # B8: g/G top/bottom everywhere, run moved to !; B40: q backs out, quits (⚠) only at the top of Home
    for scope in ("control", "home", "mind"):
        assert {k: keys.lookup(scope, k) for k in want} == want
    # B8: the paging keys and the top/bottom verbs name one move in every scrolling view
    assert [keys.navigation(s, k) for s in ("home", "control", "mind") for k in (curses.KEY_PPAGE, curses.KEY_NPAGE, curses.KEY_HOME, curses.KEY_END, "g", "G", "x")] == \
        ["page_up", "page_down", "top", "bottom", "top", "bottom", None]*3
    assert keys.lookup("home", "p") == "pin" and keys.lookup("control", "p") == "pin"   # Control: pin a memory (Knowledge)
    assert [keys.lookup("control", str(n)) for n in range(9)] == ["section"]*9 and keys.lookup("home", "3") is None
    assert keys.lookup("control", "f") is None and keys.lookup("home", "f") is None   # no refresh key: views refresh on events
    assert keys.lookup("control", "b") is None
    # plan 35 T12: Lucy Control's r reverts a self-modified version, R restores a checkpoint (Knowledge); not on Home
    assert keys.lookup("control", "r") == "revert" and keys.lookup("control", "R") == "restore"
    assert keys.lookup("home", "r") is None and keys.lookup("home", "c") is None
    # curses codes name the same keys
    assert keys.lookup("home", "\n") == "open" and keys.lookup("home", curses.KEY_ENTER) == "open"
    assert keys.lookup("home", "\x1b") == "back" and keys.lookup("home", " ") == "hold"
    assert keys.lookup("fkeys", curses.KEY_F1) == "help"
    assert keys.name(curses.KEY_F12) == "F12" and keys.name("x") == "x" and keys.name(curses.KEY_UP) is None


def test_destructive_keys_confirm():
    assert keys.DESTRUCTIVE == frozenset({"approve", "always_allow", "reject", "run", "stop", "undo", "forget", "revert", "restore",
                                          "terminate", "kill", "start_service", "stop_service", "restart_service"})   # t / K: the Inspector's process signals (B12)
    assert isinstance(keys.DESTRUCTIVE, frozenset)
    for scope in SCOPES:
        for key, verb in keys.table()[scope].items():
            assert (keys.lookup(scope, key) in keys.DESTRUCTIVE) == (verb in keys.DESTRUCTIVE)
    ran = []
    ask = keys.Confirm("⚠ Approve #3?", lambda: ran.append(1))
    # a destructive verb must come back as a Confirm; anything else is refused before it can be shown as done
    for verb in sorted(keys.DESTRUCTIVE):
        assert keys.guard(verb, ask) is ask
        with pytest.raises(keys.Unguarded):
            keys.guard(verb, Future())
        with pytest.raises(keys.Unguarded):
            keys.guard(verb, "done")
    assert keys.guard("open", None) is None and isinstance(keys.guard("edit", Future()), Future)
    assert keys.guard("toggle", ask) is ask   # a row may ask for more than the grammar requires, never less
    # only y / Y answers yes; every other key (n, Esc, a rebound key) cancels
    for ch in ("n", "N", "\x1b", "a", "A", "g", "\n", " "):
        assert keys.answer(ask, ch) is False
    assert ran == []
    assert keys.answer(ask, "y") is True and keys.answer(ask, "Y") is True and ran == [1, 1]


def test_config_edit_never_rebinds_the_confirmation(monkeypatch):
    """Security: whatever the config says (even the repo file, past the schema), y/n stay the ⚠ answer, Q stays
    unbound, destructiveness is the verb's (in code) whatever key carries it, and a made-up verb is dropped."""
    raw_table(monkeypatch, common={"y": "open", "Y": "run", "n": "back", "N": "approve", "Q": "back", "k": "approve", "a": "open",
                     "z": "approve_now", "Enter": "open"},
             home={"y": "pin", "p": "pin"}, control={"n": "section", "1": "section"})
    for scope in ("common", "home", "control", "fkeys"):
        for ch in ("y", "Y", "n", "N", "Q"):
            assert keys.lookup(scope, ch) is None, (scope, ch)
    assert keys.lookup("home", "k") == "approve" and "approve" in keys.DESTRUCTIVE   # a new key for approve still confirms
    assert keys.lookup("home", "a") == "open"                                          # approve moved off a: a no longer approves
    assert keys.lookup("home", "z") is None                                            # unknown verb dropped
    problems = keys.check()
    assert any("'y'" in p and "reserved" in p for p in problems), problems
    assert any("approve_now" in p for p in problems), problems
    ran = []
    ask = keys.Confirm("⚠ Run?", lambda: ran.append(1))
    assert keys.answer(ask, "n") is False and keys.answer(ask, "y") is True and ran == [1]
    # Settings refuses such an edit outright, and nothing in config can name what is destructive
    for value in ({"y": "open"}, {"n": "back"}, {"Q": "back"}, {"k": "approve_now"}):
        with pytest.raises(ValueError):
            lucy_settings.validate("lucytop.yaml:ui.keys.common", value)
    assert lucy_settings.validate("lucytop.yaml:ui.keys.home", {"p": "pin", "P": "pin"}) == {"p": "pin", "P": "pin"}
    # and a hand-written settings.yaml carrying them is ignored whole for that scope: the shipped keys stay
    monkeypatch.undo()
    override(common={"y": "approve", "e": "edit"})
    assert keys.lookup("common", "y") is None and keys.lookup("common", "a") == "approve"
    for locked in ("lucytop.yaml:ui.keys.fkeys", "lucytop.yaml:ui.keys.destructive", "lucytop.yaml:ui.keys"):
        assert lucy_settings.spec(locked) is None, locked


def test_fkeys_as_today_plus_f1_f4_f9_f12():
    assert keys.table()["fkeys"] == {"F1": "help", "F2": "home", "F3": "connections", "F4": "lucy", "F5": "lazy",
                                     "F6": "grid", "F7": "logs", "F8": "control", "F9": "luke", "F10": "mind", "F12": "pause"}
    assert keys.fkey("mind") == "F10" and keys.free_fkeys() == ["F11"]   # F10 picked through the collision check
    assert lucy_config.get("ui.pause_key") == "F12"
    # today's tmux root bindings keep their keys (cli.py binds F2-F8 to these panes)
    import inspect
    import lucytop.cli as cli
    source = inspect.getsource(cli)
    for pane, fkey in (("Home", "F2"), ("T", "F3"), ("C", "F4"), ("B", "F5"), ("Rail", "F6"), ("Logs", "F7")):
        assert f'("{pane}","{fkey}")' in source, (pane, fkey)
    assert '"F8",control_action()' in source
    # no F-key outside fkeys, no letter inside it
    for scope in ("common", "home", "control"):
        assert not [k for k in keys.table()[scope] if k.startswith("F") and k[1:].isdigit()]
    with pytest.raises(ValueError):
        lucy_settings.validate("lucytop.yaml:ui.pause_key", "F9")   # F9 is Luke now


def test_help_renders_scope_table():
    lines = lucy_help.lines("control", 80)
    text = "\n".join(lines)
    assert lines and all(len(line) <= 80 for line in lines)
    assert "Lucy Control" in lines[0]
    for want in ("Enter", "open / zoom", "Esc", "back", "0–9", "always allow", "A ", "F1", "help", "F12", "pause",
                 "F9", "Luke", "ask Lucy"):
        assert want in text, want
    assert "pin (a zoomed tile; a memory)" in text and "forget" in text   # Control pins and forgets a memory (Knowledge)
    assert any("⚠" in line and "approve" in line for line in lines)        # destructive verbs are marked
    assert "open / zoom ⚠" not in text and "approve ⚠" in text
    home = "\n".join(lucy_help.lines("home", 80))
    assert "pin" in home and "0–9" not in home and "Home" in lucy_help.lines("home", 80)[0]
    from lucytop.lucy.mcp import CONFIRMING   # beta B21: help never reads as a pending ⚠ question
    assert not any(CONFIRMING.search(line) or "y/n" in line for line in lucy_help.lines("home", 200)+lines)
    narrow = lucy_help.lines("home", 30)
    assert narrow and all(len(line) <= 30 for line in narrow) and "pin" in "\n".join(narrow)
    assert len(lucy_help.lines("control", 120)) < len(lucy_help.lines("control", 40))   # two columns when wide
    # a rebound key shows as rebound
    override(home={"P": "pin"})
    assert any(line.lstrip().startswith("P ") or " P " in line for line in lucy_help.lines("home", 80))


@pytest.mark.parametrize("raw", ["garbage", None, ["a"], {"common": ["a"], "home": "p", "control": 3, "fkeys": None}])
def test_malformed_keys_fall_back_to_builtin_with_notice(monkeypatch, raw):
    real = lucy_config.get
    monkeypatch.setattr(lucy_config, "get", lambda path: raw if path == "ui.keys" else real(path))
    assert keys.table() == keys.DEFAULTS
    assert keys.lookup("control", "a") == "approve" and keys.lookup("home", "p") == "pin" and keys.lookup("fkeys", "F1") == "help"
    assert keys.notice() and "built-in" in keys.notice()
    assert any("built-in" in p for p in keys.check())
    assert lucy_help.lines("control", 80)


def test_one_malformed_scope_falls_back_alone(monkeypatch):
    real = lucy_config.get
    shipped = dict(real("ui.keys"))
    monkeypatch.setattr(lucy_config, "get", lambda path: {**shipped, "home": "p"} if path == "ui.keys" else real(path))
    assert keys.lookup("home", "p") == "pin" and "ui.keys.home" in keys.notice()
    assert "common" not in keys.notice()


def test_missing_keys_never_raise(monkeypatch):
    def missing(path):
        raise KeyError(f"config/lucytop.yaml: {path}")
    monkeypatch.setattr(lucy_config, "get", missing)
    assert keys.table() == keys.DEFAULTS and keys.lookup("home", "\n") == "open"
    assert "built-in" in keys.notice() and keys.check()
    assert lucy_help.lines("home", 60)


def test_shipped_table_matches_builtin_and_no_notice():
    assert keys.table() == keys.DEFAULTS and keys.notice() is None


def test_dispatch_confirms_before_any_destructive_act():
    for verb in sorted(keys.DESTRUCTIVE):
        scope = "home" if verb in ("terminate", "kill") else "control"
        key = next(k for sc in ("common", scope) for k, v in keys.table()[sc].items() if v == verb)
        called = []
        got = keys.dispatch(scope, key, lambda v: called.append(v) or "done", confirm_text=f"⚠ {verb}?")
        assert isinstance(got, keys.Confirm) and got.text == f"⚠ {verb}?" and called == []
        for ch in ("n", "N", "\x1b", key, "a", "\n"):
            assert keys.answer(got, ch) is False and called == []
        assert keys.answer(got, "y") is True and called == [verb]
    called = []
    assert keys.dispatch("control", "e", lambda v: called.append(v) or "edited", confirm_text="unused") == "edited" and called == ["edit"]
    assert keys.dispatch("control", "y", lambda v: called.append(v), confirm_text="x") is None and called == ["edit"]   # unbound: nothing


def test_memory_verbs_in_control_no_collision():
    """Knowledge's New automatic memories rows: p pins, F forgets (destructive, ⚠); no collision with common, and f
    stays unbound in Control (no refresh key)."""
    assert keys.lookup("control", "p") == "pin" and keys.lookup("control", "F") == "forget"
    assert "forget" in keys.DESTRUCTIVE and "pin" not in keys.DESTRUCTIVE
    assert keys.lookup("control", "f") is None and keys.check() == []
    assert keys.lookup("home", "F") is None   # control only


@pytest.mark.parametrize("control,crossed", [(None, False), ({"c": "restore"}, True)])
def test_check_warns_on_one_key_with_two_meanings_across_journeys(monkeypatch, control, crossed):
    """B32: keys.check() reports a key bound to different verbs in two scopes a user moves between (ui.key_journeys);
    the shipped table has none (Control's restore is R, the Mind window's c closes a pane)."""
    real = lucy_config.get
    shipped = dict(real("ui.keys"))
    if control:
        monkeypatch.setattr(lucy_config, "get", lambda path: {**shipped, "control": {**shipped["control"], **control}}
                            if path == "ui.keys" else real(path))
    assert any("one key, one meaning" in p and "'c'" in p for p in keys.check()) is crossed
