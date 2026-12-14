"""Self-modification trials (plan 35 T10): measures, probes, the trial and its decision, the watch's rollback, the task
runner's variant routing, and the selfmod_propose proposal (applied only through decide() after a passed trial, I21).
Each test runs in its own scratch HOME; probes are scored with a fake search."""
import json
import re
import time
from pathlib import Path

import pytest

import lucytop.core.config as lucy_config
import lucytop.knowledge.selfmod as lucy_selfmod
import lucytop.knowledge.trial as lucy_trial
import lucytop.plane.store as lucy_store

NAME = "memory.thresholds.fast.novel"
PROBE = {"kind": "recall", "query": "nginx restarts", "expect": "memory:probe", "ref": "probe"}
DAY = 86400


@pytest.fixture(autouse=True)
def fresh():
    lucy_config.data_dir().mkdir(mode=0o700, parents=True, exist_ok=True)
    lucy_config.reset()
    yield
    lucy_config.reset()


def search(rank):
    """A fake recall: the probe's expected hit at rank (1 = first; 0 = missing)."""
    return lambda q, k: [{"id": f"memory:x{i}"} for i in range(max(0, rank-1) if rank else 3)] + \
        ([{"id": PROBE["expect"]}] if rank else [])


def candidate(share=1.0):
    lo, hi = lucy_selfmod.TUNABLES[NAME]
    return round(lucy_selfmod.read(NAME) + share*lucy_selfmod.step_share()*(hi-lo), 6)


def runs(n=8, kinds=("memory_propose", "mind_reflect"), variant="candidate", ok=True):
    return [{"id": f"{variant}{i}", "task": kinds[i % len(kinds)], "variant": variant, "ok": ok, "invalid": not ok,
             "cited": False} for i in range(n)]


PNAME = "memory_propose"   # a prompt candidate runs live on trial_share of runs: it may be self-applied after a passed trial


def ptext(extra="Keep each memory to one sentence."):
    return lucy_config.prompt_layers(PNAME)["effective"] + "\n" + extra


def start(now, age_days=4, base=0.5, value=None, the_runs=None, measures=None, prompt=None):
    """A trial in progress: a tunable candidate (NAME), or with prompt a prompt candidate (PNAME, that text)."""
    t = {"id": f"t{now}", "name": PNAME if prompt else NAME, "kind": "prompt" if prompt else "tunable",
         "candidate": prompt or (candidate() if value is None else value),
         "current": None if prompt else lucy_selfmod.read(NAME), "started": now-age_days*DAY, "probe_base": base, "measures": measures or {},
         "runs": runs() if the_runs is None else the_runs}
    with lucy_store.connect() as db, db:
        lucy_trial._put(db, lucy_trial.TRIAL, t)
        lucy_trial._put(db, lucy_trial.PROBES, {"at": now, "items": [PROBE]})
    return t


def promotions(name=NAME):
    return [v for v in lucy_selfmod.versions(name) if v["op"] == "promote"]


def test_run_tasks_are_the_scope_prompts():
    assert lucy_trial.RUN_TASKS == lucy_selfmod.PROMPTS
    assert "selfmod_propose" in lucy_selfmod.PROTECTED_PROMPTS
    meta, _ = lucy_config.read_prompt_file(lucy_config.ROOT/"config"/"prompts"/"selfmod_propose.md")
    assert meta.get("meta") is True
    d = lucy_config.base("config/data/tasks.yaml")["selfmod_propose"]
    assert d["profile"] == "memory_judge" and d["budget"]["calls_per_day"] == 2 and d["destination"] == "result"


def test_trial_rejects_probe_regression():
    """A candidate that helps this week's work (its runs all valid, the recent measures better) but hurts older work:
    the held-out probes over all of history are worse, so it is discarded and nothing changes."""
    now = time.time()
    before = lucy_selfmod.read(NAME)
    t = start(now, base=1.0, the_runs=runs()+runs(variant="current", ok=False))
    verdict, numbers = lucy_trial.decide(t, now, search(2))
    assert verdict == "discarded" and "probes not better" in numbers["why"]
    assert numbers["probe"] == 0.5 and numbers["probe_base"] == 1.0
    assert lucy_selfmod.read(NAME) == before and promotions() == []
    with lucy_store.connect() as db:
        assert lucy_trial.current(db) is None
        assert lucy_trial._meta(db, lucy_trial.LAST)["op"] == "discarded"
        assert db.execute("SELECT COUNT(*) FROM events WHERE topic='selfmod.discarded'").fetchone()[0] == 1
    # a prompt candidate with better probes is promoted through selfmod.apply
    text = ptext()
    t = start(now, base=0.5, prompt=text)
    verdict, numbers = lucy_trial.decide(t, now, search(1))
    assert verdict == "promoted" and lucy_config.prompt_layers(PNAME)["effective"] == text
    assert promotions(PNAME)[-1]["evidence"]["probe"] == 1.0


def test_nothing_promoted_before_trial_days():
    now = time.time()
    before = lucy_selfmod.read(NAME)
    for age in (0, 1, 2.9):
        t = start(now, age_days=age)
        verdict, numbers = lucy_trial.decide(t, now, search(1))
        assert verdict == "waiting" and "trial days" in numbers["why"]
        assert lucy_selfmod.read(NAME) == before and promotions() == []
    # old enough but too few candidate runs, or one task kind only: waits, then is discarded past trial_max_days
    t = start(now, the_runs=runs(3))
    assert lucy_trial.decide(t, now, search(1))[0] == "waiting"
    t = start(now, the_runs=runs(kinds=("memory_propose",)))
    assert lucy_trial.decide(t, now, search(1))[0] == "waiting"
    t = start(now, age_days=15, the_runs=runs(3))
    verdict, numbers = lucy_trial.decide(t, now, search(1))
    assert verdict == "discarded" and "too few" in numbers["why"] and promotions() == []


def test_cooldown_and_weekly_cap(settings):
    now = time.time()
    assert lucy_trial.decide(start(now, prompt=ptext("One.")), now, search(1))[0] == "promoted"
    verdict, numbers = lucy_trial.decide(start(now, prompt=ptext("Two.")), now, search(1))
    assert verdict == "discarded" and "cooldown" in numbers["why"] and len(promotions(PNAME)) == 1
    settings(selfmod__cooldown_days=0, selfmod__max_per_week=1)
    verdict, numbers = lucy_trial.decide(start(now, prompt=ptext("Three.")), now, search(1))
    assert verdict == "discarded" and "weekly cap" in numbers["why"] and len(promotions(PNAME)) == 1
    settings(selfmod__max_per_week=2)
    assert lucy_trial.decide(start(now, prompt=ptext("Four.")), now, search(1))[0] == "promoted"
    assert len(promotions(PNAME)) == 2
    # frozen: nothing is promoted
    settings(selfmod__max_per_week=5)
    lucy_selfmod.freeze()
    verdict, numbers = lucy_trial.decide(start(now, prompt=ptext("Five.")), now, search(1))
    assert verdict == "discarded" and numbers["why"] == "frozen" and len(promotions(PNAME)) == 2


def test_guard_measure_worse_discards():
    now = time.time()
    t = start(now, the_runs=runs(8, ok=False)+runs(8, variant="current"))
    verdict, numbers = lucy_trial.decide(t, now, search(1))
    assert verdict == "discarded" and "schema_valid_rate" in numbers["why"] and promotions() == []


def test_auto_rollback_on_drift():
    now = time.time()
    prior = lucy_selfmod._override(PNAME)
    verdict, numbers = lucy_trial.decide(start(now, prompt=ptext()), now, search(1))
    assert verdict == "promoted"
    with lucy_store.connect() as db:
        w = lucy_trial._meta(db, lucy_trial.WATCH)
    assert w["name"] == PNAME and w["probe"] == 1.0
    assert lucy_trial.watch(now, search(1))[0] == "watching"
    state, numbers = lucy_trial.watch(now, search(2))   # 1.0 -> 0.5: past rollback_margin
    assert state == "rolled back" and "probes dropped" in numbers["why"]
    assert lucy_selfmod._override(PNAME) == prior   # the exact prior value (I21)
    newest = lucy_selfmod.versions(PNAME)[-1]
    assert newest["op"] == "rollback" and newest["reverts"] == numbers["version"] and newest["evidence"]["probe"] == 0.5
    with lucy_store.connect() as db:
        act = db.execute("SELECT kind, title, decided_by FROM actions ORDER BY id DESC LIMIT 1").fetchone()
        assert tuple(act) == ("rollback", f"↺ rolled back {PNAME} to before v{numbers['version']} (v{newest['version']})",
                              "selfmod")
        assert lucy_trial._meta(db, lucy_trial.WATCH) is None
        assert lucy_trial._meta(db, lucy_trial.LAST)["op"] == "rolled_back"
    # a promotion the owner changed since is never rolled back over the owner's value
    assert lucy_trial.decide(start(now+3*DAY, prompt=ptext("Again.")), now+3*DAY, search(1))[0] == "promoted"
    import lucytop.lucy.settings as lucy_settings
    owners = ptext("The owner's own words.")
    lucy_settings.set_prompt(PNAME, owners)
    state, numbers = lucy_trial.watch(now, search(2))
    assert state == "over" and "not rolled back" in numbers["why"]
    assert lucy_config.prompt_layers(PNAME)["effective"] == owners


def test_tunable_candidate_becomes_a_draft():
    """A tunable candidate never ran live during its trial: with every measure passing it becomes the owner's draft
    Decision carrying its numbers, and selfmod never applies it."""
    import lucytop.lucy.drafts as lucy_drafts
    now = time.time()
    before, override = lucy_selfmod.read(NAME), lucy_selfmod._override(NAME)
    t = start(now, base=0.5)
    verdict, numbers = lucy_trial.decide(t, now, search(1))
    assert verdict == "drafted" and numbers["probe"] == 1.0 and numbers["candidate_runs"] == 8
    assert lucy_selfmod.read(NAME) == before and lucy_selfmod._override(NAME) == override
    assert lucy_selfmod.versions(NAME) == [] and promotions() == []
    d = lucy_drafts.load(numbers["draft"])
    assert (d.kind, d.target) == ("setting", f"lucytop.yaml:{NAME}") and float(d.text) == pytest.approx(t["candidate"])
    assert "probes 0.5 -> 1.0" in d.why and "8 candidate runs" in d.why
    with lucy_store.connect() as db:
        act = db.execute("SELECT kind, state, title, payload FROM actions WHERE kind='draft' ORDER BY id DESC LIMIT 1").fetchone()
        assert act["state"] == "proposed" and NAME in act["title"] + act["payload"]
        assert lucy_trial._meta(db, lucy_trial.WATCH) is None and lucy_trial.current(db) is None
        last = lucy_trial._meta(db, lucy_trial.LAST)
        assert last["op"] == "drafted" and last["draft"] == numbers["draft"] and last["probe"] == 1.0
        assert not db.execute("SELECT 1 FROM actions WHERE decided_by='selfmod'").fetchone()
    lucy_drafts.apply(d.id)   # the owner's yes applies it as an ordinary setting (no selfmod version)
    assert lucy_selfmod.read(NAME) == pytest.approx(t["candidate"]) and lucy_selfmod.versions(NAME) == []


def test_rollback_only_of_the_active_promotion():
    v = lucy_selfmod.apply(NAME, candidate(), {"why": "test"})
    lucy_selfmod.revert(NAME, v, by="cli")
    with pytest.raises(ValueError, match="not the active"):
        lucy_selfmod.rollback(NAME, v, {"why": "again"})
    import lucytop.lucy.settings as lucy_settings
    with pytest.raises(ValueError, match="only the owner"):   # the owner's going back stays on its doors
        lucy_settings.selfmod_restore({NAME: None}, {}, "x", by="selfmod")


def test_selfmod_rollback_is_narrow():
    """lucy_settings.selfmod_rollback restores only the exact prior value of the most recent self-made version of one
    name, only with the watch's evidence; it refuses an owner's version or change, an older version, a name outside the
    scope and a call without evidence (nothing written); it works while frozen."""
    import lucytop.lucy.settings as lucy_settings
    why = {"why": "probes dropped"}

    def state():
        with lucy_store.connect() as db:
            return lucy_selfmod._override(NAME), db.execute("SELECT COUNT(*) FROM versions").fetchone()[0]
    v1 = lucy_selfmod.apply(NAME, candidate(), {"why": "one"})
    v2 = lucy_selfmod.apply(NAME, candidate(), {"why": "two"})
    before = state()
    for name, version, evidence, match in (
            ("selfmod.enabled", v2, why, "scope"), ("lucytop_claude", v2, why, "scope"), ("mind.eta", v2, why, "most recent"),
            (NAME, v1, why, "most recent"),        # an older version
            (NAME, v2, None, "evidence"), (NAME, v2, {}, "evidence"), (NAME, v2, {"why": " "}, "evidence")):
        with pytest.raises(ValueError, match=match):
            lucy_settings.selfmod_rollback(name, version, evidence)
        assert state() == before
    # the owner changed the name since: the owner's value stands
    lucy_settings.set_value(f"lucytop.yaml:{NAME}", 0.7)
    owner = state()
    with pytest.raises(ValueError, match="changed since"):
        lucy_settings.selfmod_rollback(NAME, v2, why)
    assert state() == owner
    lucy_settings.reset(f"lucytop.yaml:{NAME}")
    # an owner's version (a revert at the CLI) is never rolled back
    lucy_config.reset()
    v3 = lucy_selfmod.apply(NAME, candidate(), {"why": "three"})
    v4 = lucy_selfmod.revert(NAME, v3, by="cli")
    with pytest.raises(ValueError, match="not a self-applied promotion"):
        lucy_settings.selfmod_rollback(NAME, v4, why)
    # the most recent promotion, still in effect, while frozen: back to its exact prior value
    v5 = lucy_selfmod.apply(NAME, candidate(), {"why": "five"})
    here = lucy_selfmod.versions(NAME)[-1]
    lucy_selfmod.freeze()
    lucy_selfmod.rollback(NAME, v5, why)
    assert lucy_selfmod._override(NAME) == ((True, here["prior"]) if here["prior_set"] else (False, None))
    assert lucy_selfmod.versions(NAME)[-1]["op"] == "rollback" and not lucy_selfmod.enabled()


def test_trial_share_routes_variant(setup_tasks):
    ids = [f"memory_propose:{i}:abc" for i in range(400)]
    picked = [lucy_trial.variant(i, 0.5) for i in ids]
    assert picked == [lucy_trial.variant(i, 0.5) for i in ids]   # stable
    assert 150 < picked.count("candidate") < 250
    assert all(lucy_trial.variant(i, 0.05) == "current" or lucy_trial.variant(i, 0.5) == "candidate" for i in ids)
    # a prompt trial: candidate runs of the task using that prompt get the candidate text, and each run records its variant
    text = "You propose memories. CANDIDATE VERSION. Return JSON."
    with lucy_store.connect() as db, db:
        lucy_trial._put(db, lucy_trial.TRIAL, {"id": "tp", "name": "memory_propose", "kind": "prompt", "candidate": text,
                                               "current": "", "started": time.time(), "probe_base": 0.5, "runs": []})
    runner, gw, tasks = setup_tasks({"memory_propose": "memory_propose"}, ["{}"]*40)
    with lucy_store.connect() as db:
        made = []
        for i in range(20):
            run = tasks.queue(db, "memory_propose", "demand", input={"n": i})
            made.append(run)
            runner.step(db, [])
        for _ in range(3):
            runner.step(db, [])
        assert not db.execute("SELECT 1 FROM tasks WHERE state IN ('queued','running')").fetchone()
        prompts = {c["run"]: c["prompt"] for c in gw.calls}
        for run in made:
            body = json.loads(db.execute("SELECT input FROM tasks WHERE id=?", (run,)).fetchone()[0])
            assert body["variant"] == {"trial": "tp", "variant": lucy_trial.variant(run)}
            assert (prompts[run] == text) == (body["variant"]["variant"] == "candidate")
        assert {lucy_trial.variant(r) for r in made} == {"candidate", "current"}
        t = lucy_trial.current(db)
        assert sorted(r["id"] for r in t["runs"]) == sorted(made)
        assert {r["variant"] for r in t["runs"]} == {"candidate", "current"}


@pytest.fixture
def setup_tasks(monkeypatch, tmp_path):
    """A runner over the shipped schemas with a scripted gateway that records the prompt of each call."""
    import lucytop.llm.gateway as lucy_llm
    import lucytop.plane.tasks as tasks

    class Call:
        def __init__(self, result):
            self.result = result

        def poll(self):
            return self.result

        def cancel(self):
            pass

    class Gateway:
        def __init__(self, answers):
            self.answers, self.calls = list(answers), []

        def __call__(self, d, run, prompt, payload):
            self.calls.append({"run": run, "prompt": prompt})
            return Call(lucy_llm.Result(self.answers.pop(0), {"in_bytes": 1, "out_bytes": 1, "truncated": False},
                                        "claude", None, 5, "ok", ""))

    def make(names, answers):
        defs = {n: {"prompt": p, "profile": "memory_text", "recipe": "memory_propose", "trigger": {"demand": n}, "tools": [],
                    "output": {"schema": "mind_label"}, "destination": "result",
                    "budget": {"calls_per_day": 500, "in_bytes_per_day": 10**9}, "enabled": True} for n, p in names.items()}
        monkeypatch.setattr(tasks, "_raw", lambda: defs)
        gw = Gateway(answers)
        monkeypatch.setattr(tasks, "_start", gw)
        return tasks.Runner("h"), gw, tasks
    return make


def test_selfmod_propose_is_a_proposal():
    """The task's output starts a trial and applies nothing (I21); a value past the step or out of range, a wrong name,
    or a second proposal while a trial runs is rejected."""
    lo, hi = lucy_selfmod.TUNABLES[NAME]
    cur, step = lucy_selfmod.read(NAME), round(lucy_selfmod.step_share()*(hi-lo), 6)
    meta = {"target": NAME, "kind": "tunable", "current": cur, "lo": lo, "hi": hi, "step": step, "probe_base": 0.4,
            "measures": {"reuse": 0.2}}
    run = {"id": "selfmod_propose:1:aa", "input": {"meta": meta}}
    with lucy_store.connect() as db:
        assert "target" in lucy_trial.accept(db, run, {"name": "mind.eta", "value": 0.1, "why": "x"}, None)
        assert "step" in lucy_trial.accept(db, run, {"name": NAME, "value": cur+2*step, "why": "x"}, None)
        assert "outside" in lucy_trial.accept(db, run, {"name": NAME, "value": hi+1, "why": "x"}, None)
        assert "number" in lucy_trial.accept(db, run, {"name": NAME, "value": True, "why": "x"}, None)
        assert lucy_trial.current(db) is None
        assert lucy_trial.accept(db, run, {"name": NAME, "value": cur+step, "why": "fewer near-duplicates"}, None) is None
        t = lucy_trial.current(db)
        assert t["candidate"] == pytest.approx(cur+step) and t["probe_base"] == 0.4 and t["runs"] == []
        assert "in progress" in lucy_trial.accept(db, run, {"name": NAME, "value": cur+step, "why": "x"}, None)
    assert lucy_selfmod.read(NAME) == cur and lucy_selfmod.versions(NAME) == []   # nothing applied


def test_review_queues_one_target(settings, monkeypatch):
    import lucytop.plane.pause as lucy_pause
    import lucytop.plane.tasks as tasks
    now = time.time()
    got = {"reuse": 0.5}
    monkeypatch.setattr(lucy_trial, "measures", lambda since, now=None, db=None, mind=None: dict(got))
    with lucy_store.connect() as db, db:
        lucy_trial._put(db, lucy_trial.PROBES, {"at": now, "items": [PROBE]})
    assert lucy_trial.review(now, search(1)) is None   # the baseline is taken
    with lucy_store.connect() as db:
        assert lucy_trial._meta(db, lucy_trial.BASE)["measures"] == got
    assert lucy_trial.review(now, search(1)) is None   # no drift
    got["reuse"] = 0.3   # 0.2 worse: past review_threshold 0.10
    line = lucy_trial.review(now, search(1))
    assert line.startswith("selfmod_propose queued for ") and "reuse" in line
    with lucy_store.connect() as db:
        rows = db.execute("SELECT input FROM tasks WHERE name='selfmod_propose'").fetchall()
        assert len(rows) == 1
        body = json.loads(rows[0][0])
        assert body["input"]["target"] == body["meta"]["target"] and body["meta"]["probe_base"] == 1.0
        assert lucy_trial.review(now, search(1)) is None   # one open run at a time
        db.execute("UPDATE tasks SET state='done'")
        db.commit()
        lucy_pause.on(db, "cli")
        assert lucy_trial.review(now, search(1)) is None   # paused (F12)
        lucy_pause.off(db, "cli")
    lucy_selfmod.freeze()
    assert lucy_trial.review(now, search(1)) is None   # frozen


def test_measures_and_probes():
    import lucytop.knowledge.memory as lucy_memory
    now = time.time()
    with lucy_store.connect() as db:
        for i, text in enumerate(["nginx restarts after config reload", "nginx restarts after config reload",
                                  "postgres listens on port 5432", "the backup runs at night on battery"]):
            lucy_memory.remember(text, db=db, now=now-i*30*DAY, form=("episode", "relation")[i % 2])
        m = lucy_trial.measures(now-DAY, now, db)
        assert set(m) == set(lucy_trial.DIRECTION)
        assert m["near_duplicate_share"] == 0.25 and m["owner_corrections"] == 0
        items = lucy_trial.build_probes(db, now, docs=[("manual", "doc:man:ls", "man:ls", "ls list directory contents", 1)])
        assert {p["kind"] for p in items} == {"recall", "summary"} and len(items) <= 20
        assert {p["expect"] for p in items if p["kind"] == "recall"} >= {"memory:"+r[0] for r in
                                                                        db.execute("SELECT id FROM memories WHERE text LIKE 'postgres%'")}
        kept = lucy_trial.probes(db, now)
        assert lucy_trial.probes(db, now+DAY) == kept   # not rebuilt before probe_refresh_days
    assert lucy_trial.score([PROBE, PROBE], search(2)) == 0.5 and lucy_trial.score([PROBE], search(0)) == 0.0
    assert lucy_trial.drift({"reuse": 0.5, "recall_p95_ms": 100}, {"reuse": 0.3, "recall_p95_ms": 150}) == \
        {"reuse": 0.2, "recall_p95_ms": 0.5}


# The owner's doors stay out of every model path (security review note: `by` is a caller-asserted string) ----------------

SRC = Path(lucy_config.ROOT)/"src"/"lucytop"
MODEL_PATHS = ("lucy/mcp.py", "llm/tools.py", "llm/chains.py", "plane/tasks.py")


def test_owner_doors_never_called_from_model_paths():
    """revert, restore, unfreeze (and the watch's rollback) are never called or imported by the MCP server, the tool
    catalog, chains or the task runner; Control and the CLI pass a literal door."""
    for rel in MODEL_PATHS:
        text = (SRC/rel).read_text()
        for fn in ("revert", "restore", "unfreeze", "rollback"):
            hits = re.findall(rf"(?:\.|\b){fn}\s*\(", text)
            assert not hits, (rel, fn, hits)
        assert "selfmod_restore" not in text and "import lucytop.knowledge.selfmod" not in text, rel
    # the routing half of trial.py (what the task runner imports) never imports selfmod at module level
    top = [line for line in (SRC/"knowledge"/"trial.py").read_text().splitlines() if line.startswith(("import ", "from "))]
    assert not [line for line in top if "selfmod" in line], top
    for rel in ("ui/control.py", "knowledge/selfmod.py"):
        for m in re.finditer(r"(?:revert|restore|unfreeze)\([^)]*by=([^,)]+)", (SRC/rel).read_text()):
            assert m.group(1) in ('"control"', '"cli"', "by"), (rel, m.group(0))
    import lucytop.llm.tools as lucy_tools
    assert not [t for t in lucy_tools.CATALOG if re.search("selfmod|revert|restore|unfreeze|checkpoint", t)]



def test_review_stops_between_probes(monkeypatch):
    """The owner returns while the probes are scored: nothing is decided and the trial stays."""
    now = time.time()
    t = start(now)
    asked = []
    woke = lambda: len(asked) > 0
    def slow(q, k):
        asked.append(q)
        return search(1)(q, k)
    with lucy_store.connect() as db, db:
        lucy_trial._put(db, lucy_trial.PROBES, {"at": now, "items": [PROBE, PROBE, PROBE]})
    assert lucy_trial.review(now, slow, stop=woke) is None
    assert len(asked) == 1 and promotions() == []
    with lucy_store.connect() as db:
        assert lucy_trial.current(db)["id"] == t["id"]
    assert lucy_trial.review(now, search(1)).startswith("selfmod drafted")   # a tunable: the owner's draft


# The CLI (plan 35 T12): an owner door, by "cli" --------------------------------------------------------------------------

def cli(*argv):
    import argparse
    import io
    out = io.StringIO()
    code = lucy_selfmod.run_cli(argparse.Namespace(selfmod=list(argv)), out=out)
    return code, out.getvalue()


def test_cli_selfmod_commands():
    original = lucy_selfmod._override(NAME)
    code, out = cli("status")
    assert code == 0 and "self-modification: enabled" in out and "trial: none" in out
    v = lucy_selfmod.apply(NAME, candidate(), {"why": "fewer near-duplicates"})
    code, out = cli("versions")
    assert code == 0 and f"{NAME}: 1 version" in out and f"v{v} promote" in out and "->" in out
    code, out = cli("versions", NAME)
    assert code == 0 and f"v{v} promote" in out
    assert cli("versions", "lucytop_claude")[0] == 2   # out of scope
    code, out = cli("checkpoint", "mine")
    assert code == 0 and "checkpoint mine taken" in out
    assert cli("checkpoint", "mine")[0] == 2   # labels are unique
    code, out = cli("revert", NAME, str(v))
    assert code == 0 and f"reverted {NAME} to before v{v}" in out and lucy_selfmod._override(NAME) == original
    code, out = cli("revert", NAME, str(v))
    assert code == 2 and "refused" in out   # changed since
    code, out = cli("restore", "mine")
    assert code == 0 and NAME in out and lucy_selfmod.read(NAME) == pytest.approx(candidate(0))
    assert cli("restore", "nope")[0] == 2
    code, out = cli("freeze")
    assert code == 0 and "frozen" in out and not lucy_selfmod.enabled()
    code, out = cli("status")
    assert "FROZEN" in out and f"{NAME}: v" in out and "checkpoints: mine" in out
    code, out = cli("unfreeze")
    assert code == 0 and lucy_selfmod.enabled()
    for bad in (("bogus",), ("revert", NAME), ("status", "x"), ("restore",)):
        code, out = cli(*bad)
        assert code == 2 and "usage" in out
    with lucy_store.connect() as db:
        dec = [r[0] for r in db.execute("SELECT decided_by FROM actions WHERE kind='rollback'")]
    assert dec and set(dec) == {"selfmod"}
