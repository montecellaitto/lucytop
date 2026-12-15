import os
import time
from concurrent.futures import Future

import pytest

import lucytop.core.config as lucy_config
import lucytop.ui.control as ctl
import lucytop.plane.service as lucy_service
import lucytop.lucy.settings as lucy_settings
import lucytop.plane.store as lucy_store
from tests.ui.helpers import FakeTmux, Screen, drive_view, settled  # noqa: F401

FLOOR = "lucytop.yaml:collector.floor_seconds"


@pytest.fixture(autouse=True)
def fresh():
    lucy_config.reset()
    yield
    lucy_config.reset()


class Inline:
    """Runs jobs at once so a test can step the pane without threads."""
    def submit(self, fn, *a):
        f = Future()
        try:
            f.set_result(fn(*a))
        except Exception as exc:
            f.set_exception(exc)
        return f

    def shutdown(self, **kw):
        pass


def pane(kind):
    c = ctl.Control(kind, pool=Inline(), which=lambda tool: None)
    for _ in range(4):
        c.tick()
    return c


def test_settings_lines():
    """Default and yours; a locked row (🔒, "locked" on the first only); [restart] on a restart setting only."""
    entries = lucy_settings.entries()
    rows = ctl.settings_lines(entries, 200, "paths.data_dir", 0)
    assert "🔒" in rows[0] and "locked" in rows[0]
    other = ctl.settings_lines(entries, 200, "paths.", 1)
    assert "🔒" in other[0] and "locked" not in other[0]
    restart = lucy_config.get("ui.settings.words")["after_restart"]   # B44: in words, not "[restart]"
    assert restart in ctl.settings_lines(entries, 200, "read_pane_lines")[0]
    assert restart not in ctl.settings_lines(entries, 200, "grid_min")[0]
    narrow = ctl.settings_lines(entries, 42, "connections.yaml:", 0)[0]   # fw3b regression: a narrow selected row keeps its value
    assert len(narrow) <= 42 and " = " in narrow and narrow.rstrip().endswith(restart)
    lucy_settings.set_value(FLOOR, 120)
    rows = ctl.settings_lines(lucy_settings.entries(), 200, "floor_seconds")
    assert len(rows) == 1 and "120" in rows[0] and "default 300" in rows[0]


@pytest.mark.parametrize("entry, target", [
    ({"file": "lucytop.yaml", "path": "intervals.jobs.cpu"}, "the collector"),
    ({"file": "lucytop.yaml", "path": "limits.read_pane_lines"}, "Lucy Claude"),
    ({"file": "data/connections.yaml", "path": "groups"}, "the Connections pane"),
    ({"file": "lucytop.yaml", "path": "limits.log_lines_kept"}, "the Logs pane"),
    ({"path": "ui.control.leaf_share"}, "Lucy Control"),
])
def test_restart_target(entry, target):
    """Which process reads a [restart] setting once at its start (the Settings section's ⚠ restart names it)."""
    assert ctl.restart_target(entry) == target


def test_services_lines_ages_and_watched():
    now = 1000.0
    reading = lucy_store.Reading("workloads", [], now-30, now-30+60, None, "collector")
    quiet = lucy_store.Reading("system_jobs", [], now-400, now-100, "boom", "collector")
    status = {"installed": True, "loaded": True, "alive": True, "beat_age": 3.0, "disabled": False}
    lines = ctl.services_lines(status, {"workloads": reading, "system_jobs": quiet}, {"workloads"}, 100,
                               {"workloads": 5, "system_jobs": 60, "gpu": 10}, {"gpu"}, 120, now)
    text = "\n".join(lines)
    assert "running" in text and "heartbeat 3s ago" in text
    work = next(l for l in lines if "workloads" in l)
    assert "every 5s" in work and "last 30s ago" in work and "watched" in work
    sysj = next(l for l in lines if "system_jobs" in l)
    assert "every 2m" in sysj and "last 6m ago" in sysj and "watched" not in sysj and "error" in sysj
    assert "idle" in next(l for l in lines if "gpu" in l) and "never" in next(l for l in lines if "gpu" in l)


def test_prompt_lines_diff_mode():
    layers = {"base": "One.\nTwo.\n", "yours": "One.\nTwo changed.\n", "effective": "One.\nTwo changed.\n"}
    lines = ctl.prompt_lines("p", layers, "diff", 40)
    assert "-Two." in lines and "+Two changed." in lines
    assert any("One." in l for l in lines)
    assert "(no personal override" in ctl.prompt_lines("p", {"base": "x", "yours": None, "effective": "x"}, "diff", 40)[1]
    assert ctl.prompt_lines("p", layers, "base", 40)[1] == "One."
    assert ctl.fenced("diff", "+```x```") == "````diff\n+```x```\n````\n"   # a fence inside the text is escaped


@pytest.mark.parametrize("target", sorted({w for _, _, w in ctl.RESTART_TARGETS} | {"the dashboard panes"}))
def test_every_restart_setting_has_a_restart(target, monkeypatch):
    """Beta B37: whatever reads a [restart] setting can be restarted from it (g, behind a ⚠ naming it): the pane is
    respawned with its own command, the collector kickstarted or its window respawned."""
    import lucytop.ui.sections.settings as settings
    calls = []
    def tmux(*a):
        calls.append(a)
        return "%9" if a[0] == "show-options" else ""
    monkeypatch.setattr(lucy_service, "status", lambda *a, **k: {"installed": False, "loaded": False})
    assert ctl.restart_now(target, tmux) == f"Restarted {target}"
    assert calls[-1][:3] == ("respawn-pane", "-k", "-t")
    entry = next((e for e in lucy_settings.entries() if e.get("apply") == "restart" and ctl.restart_target(e) == target), None)
    if entry:
        sec = settings.Settings()
        sec.data = [entry]
        step = sec.step("run", entry["key"])
        assert target in step.text and step.text.startswith("⚠") and step.job is not None


def test_restore_refuses_redacted_version():
    with pytest.raises(ValueError, match="redacted"):
        ctl._restore("lazy_agent", {"text": "x [redacted]", "redacted": True})


# ---- leaf in the pane (curses suspended; a fake leaf on a scratch PATH, never the real one)
FAKE_LEAF = """#!{python}
import json, os, sys, time
plan = json.load(open(os.environ["FAKE_LEAF_PLAN"]))
path = sys.argv[-1]
def saves():
    return len(open(plan["saves"]).read().splitlines()) if os.path.exists(plan["saves"]) else 0
def await_save(n):   # until the pane's watcher has handed the n-th write of this run to on_save (bounded)
    deadline = time.monotonic()+5
    while saves() < start+n and time.monotonic() < deadline:
        time.sleep(.005)
start = saves()
with open(plan["log"], "a") as f:
    f.write(json.dumps({{"argv": sys.argv[1:], "mode": os.stat(path).st_mode & 0o777, "text": open(path).read()}})+"\\n")
for n, text in enumerate(plan.get("writes", []), 1):
    time.sleep(plan.get("pause", 0))
    with open(path, "w") as f:
        f.write(text)
    await_save(n)   # each write is saved while leaf still runs, as when the user saves and keeps editing
for kind, value in plan.get("steps", []):   # in-place saves as editors do them: truncate, then write
    if kind == "sleep":
        time.sleep(value)
    elif kind == "await_save":
        await_save(value)
    else:
        with open(path, "w" if kind == "write" else "a") as f:
            f.write(value)
time.sleep(plan.get("pause", 0))
sys.exit(plan.get("code", 0))
"""




@pytest.fixture
def leaf(monkeypatch, tmp_path):
    """A fake leaf first on PATH; leaf.plan(...) sets what it does, leaf.runs() lists what it saw; curses calls are recorded."""
    import json
    import sys
    folder = tmp_path/"bin"
    folder.mkdir()
    exe = folder/"leaf"
    exe.write_text(FAKE_LEAF.format(python=sys.executable))
    exe.chmod(0o755)
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")
    log, plan_file, saves = tmp_path/"leaf.log", tmp_path/"plan.json", tmp_path/"saves.log"
    curses_calls = []
    for name in ("def_prog_mode", "endwin", "reset_prog_mode"):
        monkeypatch.setattr(ctl.curses, name, lambda n=name: curses_calls.append(n), raising=False)
    monkeypatch.setattr(lucy_config, "get", lambda key, _real=lucy_config.get: .02 if key == "ui.control.edit_watch" else _real(key))
    real_run_leaf = ctl.run_leaf

    def run_leaf(screen, path, editor, on_save, watch, mouse=None):
        """ctl.run_leaf with each on_save call noted in saves.log as it starts, so the fake leaf waits on the
        watcher's save (an event) instead of sleeping."""
        if on_save is not None:
            def on_save(text, _inner=on_save):
                with open(saves, "a") as f:
                    f.write("save\n")
                return _inner(text)
        return real_run_leaf(screen, path, editor, on_save, watch, mouse)
    monkeypatch.setattr(ctl, "run_leaf", run_leaf)

    class Leaf:
        exe = str(folder/"leaf")
        calls = curses_calls
        def plan(self, writes=(), code=0, pause=0, steps=()):
            plan_file.write_text(json.dumps({"log": str(log), "saves": str(saves), "writes": list(writes), "code": code, "pause": pause,
                                             "steps": [list(x) for x in steps]}))
        def runs(self):
            return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
    monkeypatch.setenv("FAKE_LEAF_PLAN", str(plan_file))
    found = Leaf()
    found.plan(pause=0)
    return found


def test_turn_on_off_success_marker(monkeypatch):
    """A successful on clears the collector.off marker; a successful off sets it."""
    import lucytop.plane.service as lucy_service
    lucy_service.set_disabled(True)
    monkeypatch.setattr(lucy_service, "install", lambda *a, **k: "Installed x")
    assert ctl._turn_on() == "Installed x"
    assert not lucy_service.disabled()
    monkeypatch.setattr(lucy_service, "remove", lambda *a, **k: "Removed x")
    assert ctl._turn_off() == "Removed x" and lucy_service.disabled()


# ---- Meta Prompter (drafts Lucy proposes, reviewed in leaf, applied or rejected here)


def base_text(name="lazy_agent"):
    return lucy_config.prompt_layers(name)["base"]




import lucytop.plane.actions as lucy_actions




def shown(c, height=30, width=140):
    return "\n".join(t for t, s in c.render(height, width))


def pick(c, match=lambda a: True, group=None):
    c.sel = next(i for i, (g, a) in enumerate(c.items()) if (group is None or g == group) and match(a))


def draft_action(d):
    with lucy_store.connect() as db:
        return next(a for a in lucy_actions.listing(db, states=None) if a.kind == "draft" and a.payload.get("draft") == d.id)






QUESTION = ("Do you want to make this edit to lucy_runbook.md?\n❯ 1. Yes\n  2. No", "Pick one\n❯ 1. propose\n  2. skip")
WAITING = ("Lucy is waiting for an answer — answer it there first", True)


def test_save_text_drops_the_newline_an_editor_adds():
    base = base_text()
    ctl.save_text("prompt", "lazy_agent", base+"\nMINE.\n")
    assert lucy_config.prompt_layers("lazy_agent")["yours"] == base+"\nMINE."
    assert ctl.save_text("prompt", "lazy_agent", base+"\nMINE.\n") == "no change"
    # A text that started with a trailing newline keeps it.
    lucy_settings.set_prompt("lazy_agent", base+"\nENDS.\n")
    ctl.save_text("prompt", "lazy_agent", base+"\nENDS2.\n")
    assert lucy_config.prompt_layers("lazy_agent")["yours"] == base+"\nENDS2.\n"


# ---- Task 8: the summary spec, the store and Claude Code access
import lucytop.plane.access as lucy_access



def test_store_row_shows_budget():
    mb = 1024*1024
    extra = {"summary": {"built": None, "chars": 0, "budget": 1500}, "size": 300*mb, "access": {"cli": True},
             "budget": {"used": 256*mb, "max": 2048*mb, "full": False, "last": {"at": 700.0},
                        "evicted": {"at": 820.0, "rows": {"history": 120, "events": 4}},
                        "top": [("history", 200*mb), ("metrics", 30*mb), ("changes", 5*mb)]}}
    line = " ".join(ctl.manage_lines(extra, 400, now=1000.0)[1:-1])
    assert line.startswith("Store      300.0 MB file · used 256/2048 MB")
    assert "history 200 MB · metrics 30 MB · changes 5.0 MB" in line
    assert "pass 5m ago" in line and "evicted 3m ago: history 120 · events 4" in line
    extra["budget"].update(full=True, top=None, counts={"history": 3, "changes": 4, "metrics": 5})
    line = " ".join(ctl.manage_lines(extra, 400, now=1000.0)[1:-1])
    assert "FULL" in line and "history 3 rows · changes 4 rows · metrics 5 rows" in line


def test_store_rows_fit_the_real_pane_width():
    """The Services pane is 69 columns in the default layout: used/max, FULL, the biggest tables, the pass age, the last
    eviction and the data folder total all stay visible (the Store row wraps onto its own lines)."""
    mb = 1024*1024
    extra = {"summary": {"built": None, "chars": 0, "budget": 1500}, "size": 2048*mb, "access": {"cli": True},
             "budget": {"used": 2048*mb, "max": 2048*mb, "full": True, "last": {"at": 700.0},
                        "evicted": {"at": 820.0, "rows": {"history": 120, "events": 4}},
                        "top": [("history", 1900*mb), ("metrics", 80*mb), ("changes", 30*mb)],
                        "data": {"total": 2200*mb, "max": 3072*mb, "baseline": 12*mb, "catalog": 3*mb}}}
    lines = ctl.manage_lines(extra, 67, now=1000.0)   # the pane's 69 columns less the "▶ " marker
    text = "\n".join(lines)
    assert all(len(l) <= 67 for l in lines)
    for part in ("used 2048/2048 MB", "FULL", "history 1.9 GB", "metrics 80 MB", "changes 30 MB", "pass 5m ago",
                 "evicted 3m ago: history 120 · events 4", "data 2.1/3.0 GB", "baseline 12 MB", "catalog 3.0 MB"):
        assert part in text, part
    assert "…" not in text
    assert lines[0].startswith("Summary") and lines[-1].startswith("Claude Code access")
    extra["budget"]["data"]["total"] = 3500*mb
    assert "over store.data_max_mb" in "\n".join(ctl.manage_lines(extra, 67, now=1000.0))


def test_data_folder_total(monkeypatch):
    with lucy_store.connect():
        pass
    (lucy_config.data_dir()/"other.txt").write_text("x"*5000)
    got = ctl.store_budget()["data"]
    assert got["total"] >= lucy_store.path().stat().st_size+5000
    assert got["max"] == 3072*1024*1024


def test_compact_runs_vacuum(monkeypatch):
    with lucy_store.connect() as db:
        db.executemany("INSERT INTO events(at,topic,source,payload) VALUES(0,'t','s',?)", [("x"*4000,)]*200)
        db.commit()
        db.execute("DELETE FROM events")
        db.commit()
    before = lucy_store.path().stat().st_size
    assert "Compacted" in ctl._compact()
    assert lucy_store.path().stat().st_size < before


import lucytop.plane.bus as lucy_bus


def quiet_bus(monkeypatch, status=None):
    monkeypatch.setattr(lucy_bus, "status", lambda wait=None: status or {"up": False, "reason": "no bus server answers on x"})


@pytest.mark.parametrize("line, extra, width, expected", [
    ("journal_line", {"journal": {"enabled": False, "counts": {}, "open": 0, "last": None}}, 100, "Journal    off · no entries in 24 h"),
    ("journal_line", {}, 80, "Journal    checking…"),
    ("bus_line", {"bus": {"up": False, "reason": "no bus server answers on /x/bus.sock"}}, 200,
     "Event bus  down — no bus server answers on /x/bus.sock (subscribers poll the store)"),
    ("bus_line", {}, 80, "Event bus  checking…"),
    ("install_line", {"install": {"installed": False, "version": None, "checkout": "0.2.0 (abc1234)", "behind": False}}, 140,
     "Install    not installed (checkout 0.2.0 (abc1234)) · ./install.sh installs it"),
    ("install_line", {"install": {"installed": True, "version": "0.2.0 (0000000)", "checkout": "0.2.0 (abc1234)", "behind": True}}, 140,
     "Install    installed 0.2.0 (0000000) · checkout 0.2.0 (abc1234) · u upgrades"),
    ("install_line", {"install": {"error": "boom"}}, 80, "Install    unavailable: boom"),
    ("install_line", {}, 80, "Install    checking…"),
])
def test_row_line_texts(line, extra, width, expected):
    """The Running rows' formatters, each with its "checking…" fallback before the first read."""
    kw = {"now": 100.0} if line == "journal_line" else {}
    assert getattr(ctl, line)(extra, width, **kw) == expected


def test_running_checks_on_the_service_cadence(monkeypatch):
    """Running.read: the heartbeat, job ages, the file size and the summary row on every read; launchctl, the store
    budget's COUNT(*) scans and launchctl list only every ui.control.service_seconds, and on the next read after an act."""
    from types import SimpleNamespace
    import lucytop.ui.sections.running as running
    prints, counts, sizes, lists, now = [], [], [], [], [0.0]
    monkeypatch.setattr(lucy_service, "_try", lambda run, cmd: prints.append(cmd) or None)
    monkeypatch.setattr(lucy_access, "status", lambda: {"cli": False, "server": False, "hook": False})
    real_counts, real_size = ctl.store_budget, ctl.store_size
    monkeypatch.setattr(ctl, "store_budget", lambda: counts.append(1) or real_counts())
    monkeypatch.setattr(ctl, "store_size", lambda: sizes.append(1) or real_size())
    monkeypatch.setattr(running.lucy_services, "control_entries", lambda: lists.append(1) or [])
    monkeypatch.setattr(running, "time", SimpleNamespace(monotonic=lambda: now[0], strftime=time.strftime, localtime=time.localtime))
    with lucy_store.connect():
        pass
    sec = running.Running()
    every = float(lucy_config.get("ui.control.refresh_seconds"))
    while now[0] < float(lucy_config.get("ui.control.service_seconds"))-every:
        sec.read()
        now[0] += every
    assert len(sizes) > 5 and len(prints) == 1 and len(counts) == 1 and len(lists) == 1
    now[0] += 2*every
    sec.read()
    assert len(prints) == 2 and len(counts) == 2 and len(lists) == 2
    assert sec.work(lambda: "done")() == "done"   # an act: the next read checks again at once
    sec.read()
    assert len(prints) == 3 and len(counts) == 3 and len(lists) == 3


def test_rows_fail_alone(monkeypatch):
    def boom():
        raise RuntimeError("store locked")
    monkeypatch.setattr(ctl, "journal_row", boom)
    quiet_bus(monkeypatch)
    monkeypatch.setattr(lucy_access, "status", lambda: {"cli": False, "server": False, "hook": False})
    rows = ctl.load_rows(True)
    assert rows["journal"] == {"error": "store locked"} and rows["bus"]["up"] is False
    assert "Journal    unavailable: store locked" == ctl.journal_line(rows, 100)
    assert ctl.bus_line(rows, 200).startswith("Event bus  down")


# ---- Task 10: Running rows (task runner, tasks, pause) and the AI view in Services & Tasks








# ---- plan 34 Task 5: the interim Models·GPU row (Track R renders the section later)
import lucytop.models.jobs as lucy_model_jobs
import lucytop.plane.actions as lucy_actions

GB = 1 << 30


def store_models(servers=(), models=(), gpu=(("GPU", 37.0), ("GPU memory in use", "6.00 GiB")), free=(20.0, 4.0)):
    host = lucy_store.local_host()
    with lucy_store.connect() as db:
        lucy_store.write(db, host, "model_servers", lucy_store.Records([(f"Server · {s['id']}", "x") for s in servers], list(servers)), 30, kind="state")
        lucy_store.write(db, host, "model_list", lucy_store.Records([(f"{m['server']} · {m['name']}", "x") for m in models], list(models)), 30, kind="state")
        lucy_store.write(db, host, "gpu", list(gpu), 2)
        lucy_store.write(db, host, "memory", [("Active+wired+zip", "24.0 / 48.0 GiB"), ("Inactive", f"{free[1]:.2f} GiB"),
                                              ("Free RAM", f"{free[0]:.2f} GiB")], 2)


MUP = {"id": "ollama", "kind": "ollama", "base": "http://127.0.0.1:11434", "version": "0.5.1", "up": True, "caps": ["list", "loaded", "load"]}
MDOWN = {"id": "lmstudio", "kind": "openai", "base": "http://127.0.0.1:1234/v1", "version": None, "up": False, "caps": [], "error": "no server"}
LLAMA = {"server": "ollama", "name": "llama3", "size": 4*GB, "quant": "Q4_K_M", "family": "llama", "ctx": 8192, "loaded": True,
         "mem_bytes": 5*GB, "device": "gpu", "keep_alive": None}
QWEN = dict(LLAMA, name="qwen3", loaded=False, mem_bytes=None, device=None)


def test_cli_models_status(monkeypatch, capsys):
    import argparse
    store_models([MUP, MDOWN], [LLAMA])
    assert lucy_model_jobs.run_cli(argparse.Namespace(models="status")) == 0
    out = capsys.readouterr().out
    assert "ollama  up · ollama 0.5.1" in out and "lmstudio  down" in out and "GPU" in out and "load threshold" in out
    assert lucy_model_jobs.run_cli(argparse.Namespace(models="list")) == 0
    out = capsys.readouterr().out
    assert "ollama · llama3" in out and "loaded" in out and "lmstudio" not in out


# ---- Plan 29 Task 13: Librarian, indexer, Mind and Thoughts rows in Services & Tasks; --mind show, --knowledge status
import io
import json as _json
import lucytop.knowledge.librarian as lucy_librarian
import lucytop.knowledge.library as lucy_library
import lucytop.knowledge.mind as lucy_mind
import lucytop.knowledge.recall as lucy_recall

UP = {"up": True, "pid": 4711, "model": "all-MiniLM-L6-v2", "keyword_only": False, "reason": "", "vectors": 1234,
      "first_pass": True, "halted": False, "mind": "running", "queue": [],
      "hypotheses": {"count": 12, "max": 2000, "per_voice": {"lucy": 5, "luke": 7}, "max_per_voice": 1000, "retired": 3}}


def librarian(monkeypatch, status=None):
    """The librarian's socket status (bounded in production) replaced by a fixed answer."""
    monkeypatch.setattr(lucy_librarian, "status", lambda wait=None: dict(status) if status else {"up": False})




def reload(c):
    """A fresh read of the rows: one already in flight (after an action) is swapped in first, then a new one."""
    for _ in range(2):
        c.due = 0.0; c.tick(); c.tick()


def library(docs=(), passes=None, access=()):
    with lucy_library.connect() as kdb:
        with lucy_library.write(kdb):
            for i, source in enumerate(docs):
                kdb.execute("INSERT INTO docs(id, kind, source, ref, title) VALUES(?,?,?,?,?)", (f"{source}:{i}", "manual", source, "r", "t"))
            for name, p in (passes or {}).items():
                lucy_library.set_meta(kdb, f"pass.{name}", _json.dumps(p))
            for folder in access:
                lucy_library.set_meta(kdb, f"access.{folder}", "needed")


def mind_file(now):
    m = lucy_mind.Mind(clock=lambda: now)
    try:
        for i in range(3):
            m.node(f"n{i}", "entity", f"thing {i}", now=now)
        m.edge("n0", "n1", "runs", "collector", now=now)
        m.edge("n1", "n2", "mentions", "lucy", now=now, confidence=.6, created_by="lucy", status="hypothesis")
        m.db.executemany("INSERT INTO activation(voice,node,a,t,tag) VALUES(?,?,?,?,NULL)",
                         [("lucy", "n0", .9, now), ("lucy", "n1", .5, now), ("luke", "n2", .7, now)])
    finally:
        m.close()


def test_cli_mind_show_and_status(monkeypatch):
    # --mind is parsed beside --knowledge.
    import argparse
    parser = argparse.ArgumentParser()
    lucy_recall.add_flags(parser)
    args = parser.parse_args(["--mind", "show", "lucy"])
    assert lucy_recall.wanted(args) and args.mind == ["show", "lucy"]
    # No mind yet: says so, creates nothing.
    out = io.StringIO()
    assert lucy_mind.run_cli(["show"], out) == 0 and "not started yet" in out.getvalue() and not lucy_mind.path().exists()
    now = time.time()
    mind_file(now)
    with lucy_store.connect() as db:
        lucy_store.publish(db, "mind.monologue", "lucy-claude", {"voice": "lucy", "text": "checking the disk"})
    out = io.StringIO()
    assert lucy_recall.run_cli(args, out) == 0
    text = out.getvalue()
    assert "3 nodes" in text and "2 edges" in text and "hypotheses 1 of 2000" in text and "monologue 1 today" in text
    import shutil
    import lucytop.knowledge.attention as lucy_attention
    import lucytop.ui.mindwindow as lucy_mindwindow
    monkeypatch.setattr(lucy_mind.time, "time", lambda: now)   # plan 44 T5: the very Attention card the Mind window draws
    card = {v: lucy_mindwindow.attention_card(v, lucy_attention.attention(v, now=now).as_dict(), shutil.get_terminal_size().columns)
            for v in lucy_mind.VOICES}
    out = io.StringIO()
    assert lucy_recall.run_cli(args, out) == 0 and "\n".join(card["lucy"]) in out.getvalue() and card["luke"][0] not in out.getvalue()
    out = io.StringIO()
    assert lucy_mind.run_cli(["show"], out) == 0 and all("\n".join(card[v]) in out.getvalue() for v in lucy_mind.VOICES)
    out = io.StringIO()
    assert lucy_mind.run_cli(["show", "bob"], out) == 2
    # --knowledge status: the same dream state and queue the Librarian row shows.
    monkeypatch.setattr(lucy_librarian, "status", lambda wait=None: dict(UP, queue=["apps"]))
    with lucy_store.connect() as db:
        lucy_store.publish(db, "dream.state", "librarian", {"state": "waiting", "why": "owner active"})
    library(access=("Documents",))
    out = io.StringIO()
    assert lucy_librarian.run_cli(["status"], out) == 0
    text = out.getvalue()
    assert "dreaming: waiting for idle" in text and "queue: apps" in text and "needs access to Documents" in text


@pytest.mark.parametrize("find,shows,hides", [
    ("collector.floor_seconds", ["300 s", "10–86400", "Cadence"], []),
    ("lazy_route.yaml:continuation", ["(Enter shows it)"], ["^(yes"]),
    ("connections.yaml:groups", ["a list of"], ["[\"Wi-Fi\""]),
])
def test_settings_rows_say_unit_range_and_keep_regex_and_json_behind_enter(find, shows, hides):
    """B29: one line per row, cut to the width: the unit and range (schema min/max) and description; a regex or JSON
    value is a phrase, its whole text is on Enter (setting_detail)."""
    entries = lucy_settings.entries()
    rows = [r for r in ctl.settings_lines(entries, 400, "") if f" {find.rpartition(':')[2]} " in r]
    entry = next(e for e in entries if e["key"].endswith(find))
    assert rows and all(s in rows[0] for s in shows) and not any(h in rows[0] for h in hides)
    assert all(len(r) <= 60 for r in ctl.settings_lines(entries, 60, ""))
    assert hides == [] or any(h in ctl.setting_detail(entry, "") for h in ("^(yes", "Wi-Fi"))
